use std::{
    fs::{self, OpenOptions},
    net::TcpListener,
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::Mutex,
    thread,
    time::{Duration, Instant},
};

use tauri::{AppHandle, Manager, RunEvent, WebviewUrl, WebviewWindowBuilder};

const APP_TITLE: &str = "ReCite";
const PORT: u16 = 8000;
const STARTUP_TIMEOUT: Duration = Duration::from_secs(300);

struct Backend {
    api: Child,
    worker: Child,
    port: u16,
    token: String,
}

#[derive(Default)]
struct BackendSlot(Mutex<Option<Backend>>);

pub fn run() {
    tauri::Builder::default()
        .manage(BackendSlot::default())
        .setup(|app| {
            install_signal_handler(app.handle());
            WebviewWindowBuilder::new(app, "loading", WebviewUrl::App("index.html".into()))
                .title(APP_TITLE)
                .inner_size(460.0, 300.0)
                .resizable(false)
                .center()
                .build()?;

            let handle = app.handle().clone();
            thread::spawn(move || {
                if let Err(message) = start_backend(&handle) {
                    set_error(&handle, &message);
                }
            });
            Ok(())
        })
        .on_window_event(|window, event| {
            if window.label() == "main" {
                if let tauri::WindowEvent::CloseRequested { .. } = event {
                    window.app_handle().exit(0);
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building the ReCite shell")
        .run(|app, event| match event {
            RunEvent::ExitRequested { .. } | RunEvent::Exit => cleanup(app),
            _ => {}
        });
}

#[cfg(unix)]
fn install_signal_handler(app: &AppHandle) {
    let handle = app.clone();
    thread::spawn(move || {
        let Ok(mut signals) = signal_hook::iterator::Signals::new([libc::SIGTERM, libc::SIGINT]) else {
            return;
        };
        for _ in signals.forever() {
            let _ = handle.exit(0);
            break;
        }
    });
}

#[cfg(not(unix))]
fn install_signal_handler(_app: &AppHandle) {}

fn start_backend(app: &AppHandle) -> Result<(), String> {
    let root = data_root();
    for part in ["data", "runtime", "logs"] {
        fs::create_dir_all(root.join(part))
            .map_err(|error| format!("无法创建数据目录 {}：{error}", root.display()))?;
    }
    write_env_template(&root);

    set_status(app, "正在准备运行环境…");
    let backend_dir = backend_dir(app)?;
    let python = ensure_runtime(app, &root, &backend_dir)?;

    let listener = TcpListener::bind(("127.0.0.1", PORT))
        .map_err(|_| format!("端口 {PORT} 已被占用，请先关闭占用它的程序（可能是另一个 ReCite 实例）。"))?;
    drop(listener);

    let token = uuid::Uuid::new_v4().to_string();
    let data_dir = reader_data_dir(&root);
    fs::create_dir_all(&data_dir)
        .map_err(|error| format!("无法创建资料目录 {}：{error}", data_dir.display()))?;
    set_status(app, "正在启动本地服务…");

    let api = spawn_python(
        &python,
        &backend_dir,
        &data_dir,
        &root,
        &token,
        &["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
        "api.log",
    )?;
    let worker = spawn_python(
        &python,
        &backend_dir,
        &data_dir,
        &root,
        &token,
        &["-m", "app.worker"],
        "worker.log",
    )?;
    *app.state::<BackendSlot>()
        .0
        .lock()
        .expect("backend slot") = Some(Backend {
        api,
        worker,
        port: PORT,
        token: token.clone(),
    });

    wait_until_ready(app, PORT, &root)?;

    let url: tauri::Url = format!("http://127.0.0.1:{PORT}")
        .parse()
        .map_err(|error| format!("本地地址无效：{error}"))?;
    WebviewWindowBuilder::new(app, "main", WebviewUrl::External(url))
        .title(APP_TITLE)
        .inner_size(1440.0, 920.0)
        .min_inner_size(980.0, 640.0)
        .center()
        .build()
        .map_err(|error| format!("无法打开主窗口：{error}"))?;
    if let Some(loading) = app.get_webview_window("loading") {
        let _ = loading.close();
    }
    Ok(())
}

fn data_root() -> PathBuf {
    dirs::data_dir()
        .unwrap_or_else(std::env::temp_dir)
        .join(APP_TITLE)
}

fn reader_data_dir(root: &Path) -> PathBuf {
    // Development keeps using the repository's library; the packaged app keeps
    // its library under the application data directory.
    if cfg!(debug_assertions) {
        if let Some(repo) = PathBuf::from(env!("CARGO_MANIFEST_DIR")).parent() {
            let data = repo.join("backend").join("data");
            if data.is_dir() {
                return data;
            }
        }
    }
    root.join("data")
}

fn write_env_template(root: &Path) {
    let env_path = root.join(".env");
    if env_path.exists() {
        return;
    }
    let template = "\
# ReCite 配置：填写后重启应用生效。
# 模型网关（兼容 OpenAI Chat Completions 的地址）
# OPENAI_BASE_URL=http://127.0.0.1:3425/v1
# OPENAI_API_KEY=local
# OPENAI_MODEL=
# OPENAI_VISION_MODEL=
# 上下文检索：默认关闭自动生成，避免后台消耗额度
# CONTEXTUAL_RETRIEVAL=0
# CONTEXTUAL_AUTO=0
";
    let _ = fs::write(env_path, template);
}

fn backend_dir(app: &AppHandle) -> Result<PathBuf, String> {
    if cfg!(debug_assertions) {
        let repo = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .ok_or("无法定位仓库目录")?
            .join("backend");
        if repo.join("pyproject.toml").is_file() {
            return Ok(repo);
        }
    }
    let resources = app
        .path()
        .resource_dir()
        .map_err(|error| format!("无法读取应用资源目录：{error}"))?;
    let backend = resources.join("backend");
    if backend.join("pyproject.toml").is_file() {
        Ok(backend)
    } else {
        Err(format!("应用资源缺少后端代码：{}", backend.display()))
    }
}

fn ensure_runtime(app: &AppHandle, root: &Path, backend: &Path) -> Result<PathBuf, String> {
    if cfg!(debug_assertions) {
        let dev_python = backend.join(".venv").join(python_rel());
        if dev_python.is_file() {
            return Ok(dev_python);
        }
    }

    let venv = root.join("runtime").join("venv");
    let python = venv.join(python_rel());

    // Reconcile on every launch: an app update ships a new lock file, and a
    // warm environment makes this a cheap no-op.
    set_status(app, "正在检查 Python 运行环境…");
    let uv = uv_binary(app)?;
    let log_path = root.join("logs").join("runtime.log");
    let log = open_log(&log_path)?;
    let log_err = log.try_clone().map_err(|error| error.to_string())?;

    let status = Command::new(&uv)
        .args([
            "sync",
            "--frozen",
            "--no-dev",
            "--directory",
            backend.to_string_lossy().as_ref(),
        ])
        .env("UV_PROJECT_ENVIRONMENT", &venv)
        .env("UV_PYTHON_DOWNLOADS", "automatic")
        .stdout(Stdio::from(log))
        .stderr(Stdio::from(log_err))
        .status()
        .map_err(|error| format!("无法启动 uv：{error}"))?;
    if !status.success() {
        return Err(format!(
            "依赖安装失败。日志：{}\n{}",
            log_path.display(),
            tail(&log_path, 20)
        ));
    }
    if !python.is_file() {
        return Err(format!(
            "依赖安装完成后没有找到 Python：{}",
            python.display()
        ));
    }
    Ok(python)
}

fn uv_binary(app: &AppHandle) -> Result<PathBuf, String> {
    if cfg!(debug_assertions) {
        return Ok(PathBuf::from("uv"));
    }
    let resources = app
        .path()
        .resource_dir()
        .map_err(|error| format!("无法读取应用资源目录：{error}"))?;
    let name = if cfg!(windows) { "uv.exe" } else { "uv" };
    let bundled = resources.join("bin").join(name);
    if !bundled.is_file() {
        return Err(format!("应用资源缺少 uv：{}", bundled.display()));
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = fs::set_permissions(&bundled, fs::Permissions::from_mode(0o755));
    }
    Ok(bundled)
}

fn python_rel() -> PathBuf {
    if cfg!(windows) {
        PathBuf::from("Scripts").join("python.exe")
    } else {
        PathBuf::from("bin").join("python")
    }
}

fn spawn_python(
    python: &Path,
    backend: &Path,
    data_dir: &Path,
    root: &Path,
    token: &str,
    args: &[&str],
    log_name: &str,
) -> Result<Child, String> {
    let log_path = root.join("logs").join(log_name);
    let log = open_log(&log_path)?;
    let log_err = log.try_clone().map_err(|error| error.to_string())?;
    let mut command = Command::new(python);
    command
        .args(args)
        .current_dir(backend)
        .env("READER_DATA_DIR", data_dir)
        .env("READER_URL", format!("http://127.0.0.1:{PORT}"))
        .env("READER_SHUTDOWN_TOKEN", token)
        .env("PYTHONUNBUFFERED", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::from(log))
        .stderr(Stdio::from(log_err));
    isolate_process(&mut command);
    command
        .spawn()
        .map_err(|error| format!("无法启动本地服务：{error}（日志：{}）", log_path.display()))
}

fn wait_until_ready(app: &AppHandle, port: u16, root: &Path) -> Result<(), String> {
    let client = reqwest::blocking::Client::builder()
        .timeout(Duration::from_secs(2))
        .build()
        .map_err(|error| format!("无法创建本地连接：{error}"))?;
    let started = Instant::now();
    let health = format!("http://127.0.0.1:{port}/api/health");
    let mut last_note = Instant::now();

    loop {
        if let Some(backend) = app.state::<BackendSlot>().0.lock().expect("backend slot").as_mut() {
            if let Ok(Some(status)) = backend.api.try_wait() {
                return Err(format!(
                    "本地服务启动失败（退出码 {status}）。日志：{}\n{}",
                    root.join("logs").join("api.log").display(),
                    tail(&root.join("logs").join("api.log"), 20)
                ));
            }
            if let Ok(Some(status)) = backend.worker.try_wait() {
                return Err(format!(
                    "解析 Worker 启动失败（退出码 {status}）。日志：{}\n{}",
                    root.join("logs").join("worker.log").display(),
                    tail(&root.join("logs").join("worker.log"), 20)
                ));
            }
        }

        if client
            .get(&health)
            .send()
            .map(|response| response.status().is_success())
            .unwrap_or(false)
        {
            return Ok(());
        }

        if started.elapsed() >= STARTUP_TIMEOUT {
            return Err(format!(
                "本地服务启动超时。日志：{}\n{}",
                root.join("logs").join("api.log").display(),
                tail(&root.join("logs").join("api.log"), 20)
            ));
        }
        if last_note.elapsed() >= Duration::from_secs(5) {
            last_note = Instant::now();
            set_status(
                app,
                &format!(
                    "正在启动本地服务…（{} 秒）",
                    started.elapsed().as_secs()
                ),
            );
        }
        thread::sleep(Duration::from_millis(400));
    }
}

fn set_status(app: &AppHandle, message: &str) {
    if let Some(window) = app.get_webview_window("loading") {
        if let Ok(payload) = serde_json::to_string(message) {
            let _ = window.eval(&format!("window.setStatus({payload})"));
        }
    }
}

fn set_error(app: &AppHandle, message: &str) {
    if let Some(window) = app.get_webview_window("loading") {
        if let Ok(payload) = serde_json::to_string(message) {
            let _ = window.eval(&format!("window.setError({payload})"));
        }
    }
}

fn cleanup(app: &AppHandle) {
    let backend = app
        .state::<BackendSlot>()
        .0
        .lock()
        .expect("backend slot")
        .take();
    if let Some(backend) = backend {
        stop_backend(backend);
    }
}

fn stop_backend(backend: Backend) {
    if let Ok(client) = reqwest::blocking::Client::builder()
        .timeout(Duration::from_secs(2))
        .build()
    {
        let _ = client
            .post(format!(
                "http://127.0.0.1:{}/api/internal/shutdown",
                backend.port
            ))
            .header("X-Shutdown-Token", &backend.token)
            .send();
    }
    let mut api = backend.api;
    wait_or_terminate(&mut api, Duration::from_secs(8));
    let mut worker = backend.worker;
    terminate_tree(&mut worker);
    wait_or_terminate(&mut worker, Duration::from_secs(5));
}

fn wait_or_terminate(child: &mut Child, timeout: Duration) {
    let started = Instant::now();
    while started.elapsed() < timeout {
        if let Ok(Some(_)) = child.try_wait() {
            return;
        }
        thread::sleep(Duration::from_millis(150));
    }
    terminate_tree(child);
}

fn terminate_tree(child: &mut Child) {
    #[cfg(unix)]
    unsafe {
        // Children are started in their own process group, so this reaches the
        // supervisor and its disposable job child together.
        libc::kill(-(child.id() as i32), libc::SIGTERM);
    }
    #[cfg(windows)]
    {
        let _ = Command::new("taskkill")
            .args(["/PID", &child.id().to_string(), "/T", "/F"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }
}

fn isolate_process(command: &mut Command) {
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }
}

fn open_log(path: &Path) -> Result<std::fs::File, String> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|error| error.to_string())?;
    }
    OpenOptions::new()
        .create(true)
        .append(true)
        .open(path)
        .map_err(|error| format!("无法写入日志 {}：{error}", path.display()))
}

fn tail(path: &Path, lines: usize) -> String {
    fs::read_to_string(path)
        .map(|text| {
            let all: Vec<&str> = text.lines().collect();
            let start = all.len().saturating_sub(lines);
            all[start..].join("\n")
        })
        .unwrap_or_default()
}
