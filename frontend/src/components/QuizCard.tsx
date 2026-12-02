import { useState } from 'react'
import { Check, ListChecks, X } from 'lucide-react'
import type { QuizSpec } from '../lib/declarative'

interface QuizCardProps {
  spec: QuizSpec
}

function optionLabel(index: number): string {
  return String.fromCharCode(65 + index)
}

export function QuizCard({ spec }: QuizCardProps) {
  const [selected, setSelected] = useState<number | null>(null)
  const [checked, setChecked] = useState(false)
  const correct = checked && selected === spec.answer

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
      </div>
    </figure>
  )
}
