import { useEffect, useRef } from 'react'
import * as echarts from 'echarts/core'
import { BarChart, LineChart, PieChart } from 'echarts/charts'
import {
  GridComponent,
  LegendComponent,
  TitleComponent,
  TooltipComponent,
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { EChartsCoreOption, EChartsType } from 'echarts/core'
import { ChartColumn } from 'lucide-react'
import type { ChartSpec } from '../lib/declarative'

echarts.use([
  BarChart,
  LineChart,
  PieChart,
  GridComponent,
  LegendComponent,
  TitleComponent,
  TooltipComponent,
  CanvasRenderer,
])

const PALETTE = ['#2563EB', '#D97706', '#2F6B43', '#7C3AED']
const AXIS_COLOR = '#6F6F6A'
const SPLIT_COLOR = '#EEEDE9'

function buildOption(spec: ChartSpec, colors: string[]): EChartsCoreOption {
  const title = spec.title
    ? {
        text: spec.title,
        left: 'center',
        top: 4,
        textStyle: { fontSize: 12, fontWeight: 600, color: '#222222' },
      }
    : undefined

  if (spec.type === 'pie') {
    return {
      color: colors,
      animationDuration: 350,
      title,
      tooltip: { trigger: 'item' },
      legend: {
        bottom: 0,
        type: 'scroll',
        textStyle: { fontSize: 10, color: AXIS_COLOR },
      },
      series: [
        {
          type: 'pie',
          radius: ['36%', '62%'],
          center: ['50%', spec.title ? '52%' : '47%'],
          data: spec.x.map((name, index) => ({
            name,
            value: spec.series[0]?.data[index] ?? 0,
          })),
          label: { fontSize: 10, color: '#4A4A4A' },
          itemStyle: { borderColor: '#ffffff', borderWidth: 2 },
        },
      ],
    }
  }

  const allIntegers = spec.series.every((series) =>
    series.data.every((value) => Number.isInteger(value)),
  )

  return {
    color: colors,
    animationDuration: 350,
    title,
    tooltip: { trigger: 'axis' },
    legend:
      spec.series.length > 1
        ? {
            bottom: 0,
            textStyle: { fontSize: 10, color: AXIS_COLOR },
          }
        : undefined,
    grid: {
      left: 8,
      right: 12,
      top: spec.title ? 40 : 16,
      bottom: spec.series.length > 1 ? 30 : 8,
      containLabel: true,
    },
    xAxis: {
      type: 'category',
      data: spec.x,
      axisLabel: { fontSize: 10, color: AXIS_COLOR },
      axisTick: { show: false },
      axisLine: { lineStyle: { color: '#DDDCD7' } },
    },
    yAxis: {
      type: 'value',
      name: spec.yLabel,
      nameTextStyle: { fontSize: 10, color: AXIS_COLOR },
      axisLabel: { fontSize: 10, color: AXIS_COLOR },
      splitLine: { lineStyle: { color: SPLIT_COLOR } },
      minInterval: allIntegers ? 1 : undefined,
    },
    series: spec.series.map((series) => ({
      name: series.name,
      type: spec.type,
      data: series.data,
      smooth: spec.type === 'line',
      symbolSize: 5,
      barMaxWidth: 28,
      areaStyle:
        spec.type === 'line' && spec.series.length === 1
          ? { opacity: 0.08 }
          : undefined,
      emphasis: { focus: 'series' },
    })),
  }
}

interface ChartBlockProps {
  spec: ChartSpec
  palette?: string[]
}

export function ChartBlock({ spec, palette }: ChartBlockProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<EChartsType | null>(null)
  const colors = palette && palette.length > 0 ? palette : PALETTE

  useEffect(() => {
    const element = containerRef.current
    if (!element) {
      return
    }
    const chart = echarts.init(element)
    chartRef.current = chart
    const observer = new ResizeObserver(() => chart.resize())
    observer.observe(element)
    return () => {
      observer.disconnect()
      chart.dispose()
      chartRef.current = null
    }
  }, [])

  useEffect(() => {
    const chart = chartRef.current
    if (!chart) {
      return
    }
    chart.setOption(buildOption(spec, colors), { notMerge: true })
  }, [spec, colors])

  const label = [
    spec.title ?? '统计图',
    spec.series.map((series) => series.name).join('、'),
    spec.x.join('、'),
  ]
    .filter(Boolean)
    .join('：')

  return (
    <figure className="mb-3 overflow-hidden rounded-md border border-line bg-white last:mb-0">
      <figcaption className="flex h-8 items-center gap-1.5 border-b border-line bg-[#FAFAF8] px-2.5 text-[10.5px] text-[#6F6F6A]">
        <ChartColumn size={12} className="text-accent" aria-hidden="true" />
        统计图
      </figcaption>
      <div
        ref={containerRef}
        role="img"
        aria-label={label}
        className="h-[260px] w-full"
      />
    </figure>
  )
}
