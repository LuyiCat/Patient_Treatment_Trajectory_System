<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts/core'
import { BarChart, FunnelChart, GraphChart, LineChart, PieChart, ScatterChart } from 'echarts/charts'
import {
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TitleComponent,
  TooltipComponent,
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { EChartsOption } from 'echarts'
import type { ECharts } from 'echarts/core'

echarts.use([
  BarChart,
  FunnelChart,
  GraphChart,
  LineChart,
  PieChart,
  ScatterChart,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  DataZoomComponent,
  TitleComponent,
  TooltipComponent,
  CanvasRenderer,
])

const props = withDefaults(
  defineProps<{
    option: EChartsOption
    height?: string
    loading?: boolean
    empty?: boolean
  }>(),
  { height: '280px', loading: false, empty: false },
)

const emit = defineEmits<{ chartClick: [params: unknown] }>()
const root = ref<HTMLDivElement | null>(null)
let chart: ECharts | null = null
let observer: ResizeObserver | null = null

function render() {
  if (!chart || props.empty) return
  chart.setOption(props.option, { notMerge: true, lazyUpdate: true })
}

function resize() {
  chart?.resize({ animation: { duration: 120 } })
}

onMounted(async () => {
  await nextTick()
  if (!root.value) return
  chart = echarts.init(root.value, undefined, { renderer: 'canvas' })
  chart.on('click', (params) => emit('chartClick', params))
  render()
  observer = new ResizeObserver(resize)
  observer.observe(root.value)
  window.addEventListener('resize', resize)
})

watch(
  () => props.option,
  () => render(),
  { deep: true },
)

watch(
  () => props.loading,
  (value) => {
    if (!chart) return
    if (value) chart.showLoading('default', { text: '', color: '#0f766e', maskColor: 'rgba(255,255,255,0.55)' })
    else chart.hideLoading()
  },
)

onBeforeUnmount(() => {
  observer?.disconnect()
  window.removeEventListener('resize', resize)
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div class="chart-shell" :style="{ height }">
    <div ref="root" class="chart-canvas" :style="{ height, width: '100%' }" role="img" />
    <div v-if="empty" class="chart-empty">
      <span>暂无可绘制的数据</span>
    </div>
  </div>
</template>

<style scoped>
.chart-shell {
  position: relative;
  min-width: 0;
}
.chart-empty {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  color: #849992;
  font-size: 11px;
  background: rgba(255, 255, 255, 0.76);
  pointer-events: none;
}
</style>
