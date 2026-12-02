import { Table2 } from 'lucide-react'
import type { CompareSpec } from '../lib/declarative'

interface CompareTableProps {
  spec: CompareSpec
}

export function CompareTable({ spec }: CompareTableProps) {
  return (
    <figure className="mb-3 overflow-hidden rounded-md border border-line bg-white last:mb-0">
      <figcaption className="flex h-8 items-center gap-1.5 border-b border-line bg-[#FAFAF8] px-2.5 text-[10.5px] text-[#6F6F6A]">
        <Table2 size={12} className="text-accent" aria-hidden="true" />
        <span>对比</span>
        {spec.title ? (
          <span className="min-w-0 truncate text-[10.5px] font-medium text-ink">
            {spec.title}
          </span>
        ) : null}
      </figcaption>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[12px]">
          <thead>
            <tr>
              {spec.columns.map((column, index) => (
                <th
                  key={index}
                  scope="col"
                  className="whitespace-nowrap border-b border-line bg-[#FAFAF8] px-2.5 py-1.5 text-left font-medium text-[#4A4A4A]"
                >
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {spec.rows.map((row, rowIndex) => (
              <tr key={rowIndex} className="align-top">
                {row.map((cell, cellIndex) =>
                  cellIndex === 0 ? (
                    <th
                      key={cellIndex}
                      scope="row"
                      className="border-b border-line/70 px-2.5 py-1.5 text-left font-medium leading-[1.55] text-ink"
                    >
                      {cell}
                    </th>
                  ) : (
                    <td
                      key={cellIndex}
                      className="border-b border-line/70 px-2.5 py-1.5 leading-[1.55] text-[#3D3D3D]"
                    >
                      {cell}
                    </td>
                  ),
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  )
}
