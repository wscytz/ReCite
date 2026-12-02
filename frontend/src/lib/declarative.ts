/**
 * Declarative blocks: the model returns strict JSON inside a fenced block,
 * the app validates it with Zod and renders a fixed component. Invalid data
 * never throws and never reaches a renderer; the caller shows the raw source.
 */

import { z } from 'zod'

const chartSchema = z
  .strictObject({
    type: z.enum(['bar', 'line', 'pie']),
    title: z.string().min(1).max(80).optional(),
    x: z.array(z.string().min(1).max(40)).min(1).max(24),
    series: z
      .array(
        z.strictObject({
          name: z.string().min(1).max(40),
          data: z
            .array(z.number().refine(Number.isFinite, '必须是有限数字'))
            .min(1)
            .max(24),
        }),
      )
      .min(1)
      .max(4),
    yLabel: z.string().min(1).max(40).optional(),
  })
  .superRefine((spec, ctx) => {
    if (spec.type === 'pie') {
      if (spec.series.length !== 1) {
        ctx.addIssue({
          code: 'custom',
          message: '饼图只能有一个 series',
          path: ['series'],
        })
      }
      const first = spec.series[0]
      if (first && first.data.length !== spec.x.length) {
        ctx.addIssue({
          code: 'custom',
          message: 'x 与 series.data 的长度必须一致',
          path: ['series', 0, 'data'],
        })
      }
      return
    }
    spec.series.forEach((series, index) => {
      if (series.data.length !== spec.x.length) {
        ctx.addIssue({
          code: 'custom',
          message: 'x 与每个 series.data 的长度必须一致',
          path: ['series', index, 'data'],
        })
      }
    })
  })

const compareSchema = z
  .strictObject({
    title: z.string().min(1).max(80).optional(),
    columns: z.array(z.string().min(1).max(40)).min(2).max(5),
    rows: z
      .array(z.array(z.string().max(300)).min(2).max(5))
      .min(1)
      .max(12),
  })
  .superRefine((spec, ctx) => {
    spec.rows.forEach((row, index) => {
      if (row.length !== spec.columns.length) {
        ctx.addIssue({
          code: 'custom',
          message: '每行单元格数量必须与 columns 一致',
          path: ['rows', index],
        })
      }
    })
  })

const quizSchema = z
  .strictObject({
    question: z.string().min(1).max(500),
    options: z.array(z.string().min(1).max(200)).min(2).max(6),
    answer: z.number().int().min(0),
    explanation: z.string().max(800).optional(),
  })
  .superRefine((spec, ctx) => {
    if (spec.answer >= spec.options.length) {
      ctx.addIssue({
        code: 'custom',
        message: 'answer 超出选项范围',
        path: ['answer'],
      })
    }
  })

export type ChartSpec = z.infer<typeof chartSchema>
export type CompareSpec = z.infer<typeof compareSchema>
export type QuizSpec = z.infer<typeof quizSchema>
export type DeclarativeKind = 'chart' | 'compare' | 'quiz'

export type ParsedDeclarative =
  | { ok: true; kind: 'chart'; spec: ChartSpec }
  | { ok: true; kind: 'compare'; spec: CompareSpec }
  | { ok: true; kind: 'quiz'; spec: QuizSpec }
  | { ok: false; message: string }

function errorMessage(error: z.ZodError): string {
  const issue = error.issues[0]
  if (!issue) {
    return '数据格式不正确'
  }
  const where = issue.path.length > 0 ? `${issue.path.join('.')}：` : ''
  return `${where}${issue.message}`
}

export function parseDeclarative(
  kind: string,
  source: string,
): ParsedDeclarative {
  let value: unknown
  try {
    value = JSON.parse(source)
  } catch {
    return { ok: false, message: '围栏内不是合法的 JSON' }
  }

  if (kind === 'chart') {
    const result = chartSchema.safeParse(value)
    return result.success
      ? { ok: true, kind: 'chart', spec: result.data }
      : { ok: false, message: errorMessage(result.error) }
  }
  if (kind === 'compare') {
    const result = compareSchema.safeParse(value)
    return result.success
      ? { ok: true, kind: 'compare', spec: result.data }
      : { ok: false, message: errorMessage(result.error) }
  }
  if (kind === 'quiz') {
    const result = quizSchema.safeParse(value)
    return result.success
      ? { ok: true, kind: 'quiz', spec: result.data }
      : { ok: false, message: errorMessage(result.error) }
  }
  return { ok: false, message: '未知的组件类型' }
}
