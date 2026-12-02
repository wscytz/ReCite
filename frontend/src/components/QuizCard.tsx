import { useEffect, useState } from 'react'
import { BookPlus, Check, ListChecks, X } from 'lucide-react'
import { createCard, listCards } from '../lib/api'
import type { QuizSpec } from '../lib/declarative'
import type { CardSource } from '../types'

interface QuizCardProps {
  spec: QuizSpec
  source?: CardSource
}

// Markdown re-parses while the answer streams, which can recreate the card
// component. Keep the "already sent" flag outside React so a remount cannot
// forget it or create a duplicate.
const savedQuizKeys = new Set<string>()

function quizKey(spec: QuizSpec, source?: CardSource): string {
  return [
    spec.question,
    spec.options.join('\u001f'),
    source?.chunk_id ?? '',
  ].join('\u001e')
}

function optionLabel(index: number): string {
  return String.fromCharCode(65 + index)
}

export function QuizCard({ spec, source }: QuizCardProps) {
  const [selected, setSelected] = useState<number | null>(null)
  const [checked, setChecked] = useState(false)
  const key = quizKey(spec, source)
  const [saveState, setSaveState] = useState<
    'idle' | 'saving' | 'saved' | 'error'
  >(() => (savedQuizKeys.has(key) ? 'saved' : 'idle'))
  const correct = checked && selected === spec.answer

  useEffect(() => {
    setSaveState(savedQuizKeys.has(key) ? 'saved' : 'idle')
  }, [key])

  const addToReview = async () => {
    if (saveState === 'saving' || saveState === 'saved') {
      return
    }
    setSaveState('saving')
    try {
      const pending = await listCards('pending')
      const duplicate = pending.some(
        (card) =>
          card.front === spec.question &&
          (card.source.chunk_id ?? '') === (source?.chunk_id ?? ''),
      )
      if (!duplicate) {
        const back = `正确答案：${spec.options[spec.answer]}${
          spec.explanation ? `\n\n${spec.explanation}` : ''
        }`
        await createCard({
          front: spec.question,
          back,
          source,
          status: 'pending',
        })
      }
      savedQuizKeys.add(key)
      setSaveState('saved')
      window.dispatchEvent(new Event('review-cards-changed'))
    } catch {
      setSaveState('error')
    }
  }

  const reset = () => {
    setSelected(null)
    setChecked(false)
  }

  return (
    <figure className="mb-3 overflow-hidden rounded-md border border-line bg-white last:mb-0">
      <figcaption className="flex h-8 items-center gap-1.5 border-b border-line bg-[#FAFAF8] px-2.5 text-[10.5px] text-[#6F6F6A]">
        <ListChecks size={12} className="text-accent" aria-hidden="true" />
        小测验
      </figcaption>

      <div className="px-3 py-2.5">
        <p className="text-[13px] font-medium leading-[1.6] text-ink">
          {spec.question}
        </p>

        <div
          role="radiogroup"
          aria-label="选项"
          className="mt-2 flex flex-col gap-1.5"
        >
          {spec.options.map((option, index) => {
            const isSelected = selected === index
            const isCorrect = checked && index === spec.answer
            const isWrong = checked && isSelected && index !== spec.answer
            const tone = isCorrect
              ? 'border-[#C9E2CF] bg-[#F6FBF7]'
              : isWrong
                ? 'border-[#E7C6C6] bg-[#FFF7F7]'
                : isSelected
                  ? 'border-accent/50 bg-[#F6F9FF]'
                  : 'border-line bg-white hover:bg-[#FAFAF8]'
            return (
              <button
                key={index}
                type="button"
                role="radio"
                aria-checked={isSelected}
                disabled={checked}
                onClick={() => setSelected(index)}
                className={`flex items-start gap-2 rounded-md border px-2.5 py-1.5 text-left text-[12.5px] leading-[1.55] transition-colors disabled:cursor-default ${tone}`}
              >
                <span className="mt-[1px] shrink-0 font-mono text-[10px] text-[#7C7C77]">
                  {optionLabel(index)}
                </span>
                <span className="min-w-0 flex-1 text-[#2F2F2C]">{option}</span>
                {isCorrect ? (
                  <Check
                    size={13}
                    className="mt-0.5 shrink-0 text-[#2F6B43]"
                    aria-hidden="true"
                  />
                ) : null}
                {isWrong ? (
                  <X
                    size={13}
                    className="mt-0.5 shrink-0 text-[#983434]"
                    aria-hidden="true"
                  />
                ) : null}
              </button>
            )
          })}
        </div>

        <div className="mt-2.5 flex flex-wrap items-center gap-2">
          {checked ? (
            <button
              type="button"
              onClick={reset}
              className="inline-flex h-7 items-center rounded-md border border-line px-2.5 text-[11px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1]"
            >
              再试一次
            </button>
          ) : (
            <button
              type="button"
              onClick={() => setChecked(true)}
              disabled={selected === null}
              className="inline-flex h-7 items-center rounded-md bg-ink px-2.5 text-[11px] text-white transition-colors hover:bg-[#2E2E2E] disabled:cursor-not-allowed disabled:bg-[#D4D4CF]"
            >
              检查答案
            </button>
          )}
          {checked ? (
            <span
              role="status"
              aria-live="polite"
              className={`text-[11.5px] font-medium ${
                correct ? 'text-[#2F6B43]' : 'text-[#983434]'
              }`}
            >
              {correct
                ? '回答正确'
                : `回答不正确，正确答案是 ${optionLabel(spec.answer)}`}
            </span>
          ) : null}
        </div>

        {checked && spec.explanation ? (
          <p className="mt-2 rounded-md bg-[#F7F7F5] px-2.5 py-2 text-[11.5px] leading-[1.65] text-[#4A4A4A]">
            {spec.explanation}
          </p>
        ) : null}

        <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-line/70 pt-2">
          <button
            type="button"
            onClick={addToReview}
            disabled={saveState === 'saving' || saveState === 'saved'}
            className="inline-flex h-7 items-center gap-1.5 rounded-md border border-line px-2.5 text-[11px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1] disabled:cursor-default disabled:opacity-60"
          >
            <BookPlus size={11} aria-hidden="true" />
            {saveState === 'saving'
              ? '加入中…'
              : saveState === 'saved'
                ? '已加入待审'
                : saveState === 'error'
                  ? '重试加入'
                  : '加入复习'}
          </button>
          {saveState === 'saved' ? (
            <span className="text-[10.5px] text-[#2F6B43]">
              已进入待审收件箱，可在「复习」中审核
            </span>
          ) : null}
          {saveState === 'error' ? (
            <span className="text-[10.5px] text-[#983434]">
              加入失败，请稍后重试
            </span>
          ) : null}
        </div>
      </div>
    </figure>
  )
}
