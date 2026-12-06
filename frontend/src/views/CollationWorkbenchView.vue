<template>
  <section class="page" data-module="collation">
    <header class="page-head">
      <div>
        <h2>校勘工作台</h2>
        <p class="page-desc">
          选定校勘申请后核对缺页范围，取得实际可校勘页的覆盖回执；实物缺页、未扫描与图像不可辨分别留因。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="collation-refresh" @click="reloadAll">刷新</button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" role="alert" data-testid="collation-error">{{ errorMessage }}</p>
    <p v-if="notice" class="notice-text" role="status" data-testid="collation-notice">{{ notice }}</p>

    <section class="panel" aria-label="校勘申请选择">
      <header class="panel-head">
        <h3>1. 选定校勘申请</h3>
        <span class="panel-hint">原申请始终保留，重复申请不会另起一份</span>
      </header>
      <div class="panel-body application-row">
        <label class="filter-item">
          <span>校勘申请</span>
          <select v-model.number="selectedApplicationId" data-testid="application-select" @change="loadWorkbench">
            <option :value="null">请选择校勘申请</option>
            <option v-for="app in applications" :key="app.id" :value="app.id">
              {{ app.古籍编号 }}·{{ app.册次 }}册 {{ app.页范围 }}（{{ app.status }}）
            </option>
          </select>
        </label>
        <label class="filter-item">
          <span>新建申请：古籍编号</span>
          <input v-model="newApplication.古籍编号" data-testid="application-book" placeholder="如 BK-0003" />
        </label>
        <label class="filter-item">
          <span>册次</span>
          <input v-model="newApplication.册次" data-testid="application-volume" placeholder="如 甲" />
        </label>
        <label class="filter-item">
          <span>页范围</span>
          <input v-model="newApplication.页范围" data-testid="application-range" placeholder="如 1-8" />
        </label>
        <button class="btn primary" type="button" data-testid="application-create" @click="submitApplication">
          登记校勘申请
        </button>
      </div>
    </section>

    <section v-if="workbench" class="panel" aria-label="校勘工作台" data-testid="collation-workbench">
      <header class="panel-head">
        <h3>2. 办理实际校勘</h3>
        <span v-if="workbench.原申请" class="panel-hint">
          {{ workbench.原申请.古籍编号 }}·{{ workbench.原申请.册次 }}册 {{ workbench.原申请.页范围 }}
          · 申请状态：{{ workbench.申请状态 }}
        </span>
      </header>

      <div v-if="workbench.原申请" class="panel-body">
        <div class="stat-row">
          <article class="stat-card">
            <span class="stat-label">实际可校勘页</span>
            <strong class="stat-value" data-testid="readable-count">{{ workbench.可校勘页数 }}</strong>
          </article>
          <article class="stat-card">
            <span class="stat-label">可继续办理页</span>
            <strong class="stat-value" data-testid="remaining-count">{{ workbench.可继续办理页数 }}</strong>
          </article>
          <article class="stat-card">
            <span class="stat-label">无法校勘页</span>
            <strong class="stat-value" data-testid="unreadable-count">{{ workbench.无法校勘页数 }}</strong>
          </article>
          <article class="stat-card">
            <span class="stat-label">已实际校勘页</span>
            <strong class="stat-value" data-testid="completed-count">{{ workbench.已实际校勘页.length }}</strong>
          </article>
        </div>

        <div v-if="workbench.空态" class="empty-banner" data-testid="collation-empty" role="status">
          <strong>{{ workbench.空态.类型 }}</strong>
          <p>{{ workbench.空态.说明 }}</p>
          <ul class="reason-list">
            <li>实物缺页：{{ formatPages(workbench.原因分类['实物缺页']) }}</li>
            <li>未扫描：{{ formatPages(workbench.原因分类['未扫描']) }}</li>
            <li>图像不可辨：{{ formatPages(workbench.原因分类['图像不可辨']) }}</li>
          </ul>
        </div>

        <div v-if="workbench.可校勘页.length" class="coverage-form">
          <div class="page-picker" data-testid="readable-pages">
            <label v-for="page in workbench.可校勘页" :key="page" class="page-chip">
              <input
                v-model.number="selectedPages"
                type="checkbox"
                :value="page"
                :disabled="workbench.已实际校勘页.includes(page) && !workbench.可继续办理页.includes(page)"
                :data-testid="`page-check-${page}`"
              />
              <span>第{{ page }}页</span>
            </label>
          </div>
          <div class="panel-actions">
            <button class="btn primary" type="button" data-testid="coverage-confirm" @click="confirmCoveragePages">
              确认校勘覆盖
            </button>
            <span class="panel-hint">只把实际可辨页写入覆盖回执，同一页不重复纳入</span>
          </div>
        </div>

        <div v-if="coverageReceipt" class="receipt" data-testid="coverage-receipt">
          <h4>校勘覆盖回执 {{ coverageReceipt.回执编号 }}</h4>
          <p>{{ coverageReceipt.覆盖范围 }} · 确认人 {{ coverageReceipt.确认人 }} · {{ coverageReceipt.确认时间 }}</p>
          <p data-testid="coverage-valid">有效覆盖页：{{ formatPages(coverageReceipt.有效覆盖页) }}</p>
          <p>本次新增有效页：{{ formatPages(coverageReceipt.本次新增有效页) }}</p>
          <p class="panel-hint">页图：{{ coverageImageText }}</p>
          <p v-if="coverageReceipt.未纳入页.length" class="warning-text" data-testid="coverage-rejected">
            未纳入页：
            <span v-for="item in coverageReceipt.未纳入页" :key="item.页号">
              第{{ item.页号 }}页（{{ item.原因 }}）
            </span>
          </p>
        </div>

        <table v-if="workbench.无法校勘页.length" class="data-table" data-testid="unreadable-table">
          <thead>
            <tr><th>页号</th><th>缺证原因</th><th>原因明细</th><th>实物状态</th><th>扫描状态</th><th>图像状态</th></tr>
          </thead>
          <tbody>
            <tr v-for="page in workbench.无法校勘页" :key="page.页号">
              <td>第{{ page.页号 }}页</td>
              <td>{{ page.原因 }}</td>
              <td>{{ page.原因明细.join('、') || '—' }}</td>
              <td>{{ page.实物状态 }}</td>
              <td>{{ page.扫描状态 }}</td>
              <td>{{ page.图像状态 }}</td>
            </tr>
          </tbody>
        </table>

        <div v-if="workbench.完成结果.length" class="result-list" data-testid="collation-results">
          <h4>已完成校勘记录</h4>
          <article v-for="result in workbench.完成结果" :key="result.id" class="result-card">
            <p>
              <strong>{{ result.覆盖范围 }}</strong> · 覆盖回执 {{ result.coverage_receipt_id }} ·
              实际校勘页 {{ formatPages(result.实际校勘页) }} · {{ result.完成时间 }}
            </p>
            <p class="panel-hint">结论：{{ result.校勘结论 }}</p>
            <div class="image-strip">
              <figure v-for="page in result.实际校勘页" :key="page">
                <figcaption>第{{ page }}页 · {{ result.页图[String(page)] || '—' }}</figcaption>
              </figure>
            </div>
          </article>
        </div>

        <div v-if="workbench.后续校勘责任.length" class="task-list" data-testid="follow-up-tasks">
          <h4>后续校勘责任（补扫新增可校勘页）</h4>
          <div v-for="task in workbench.后续校勘责任" :key="task.id" class="task-row">
            <span>
              责任 {{ task.id }}：第 {{ formatPages(task.页号列表) }} 页 · {{ task.来源 }} · {{ task.status }}
            </span>
            <button class="btn" type="button" :data-testid="`task-claim-${task.id}`" @click="claim(task.id)">
              领取责任
            </button>
          </div>
        </div>
      </div>
    </section>

    <section class="panel" aria-label="缺页范围核对" data-testid="missing-range-panel">
      <header class="panel-head">
        <h3>3. 扫描批缺页范围核对</h3>
        <span class="panel-hint">扫描页数只是标称值，逐页核对实物、扫描、辨认状态</span>
      </header>
      <div class="panel-body">
        <div class="application-row">
          <label class="filter-item">
            <span>扫描批</span>
            <select v-model.number="batchId" data-testid="batch-select">
              <option :value="null">请选择扫描批</option>
              <option v-for="batch in batches" :key="batch.id" :value="batch.id">
                扫描批 {{ batch.id }} · {{ batch.古籍编号 }}·{{ batch.册次 || '全册' }}册 · 标称 {{ batch.扫描页数 }} 页
              </option>
            </select>
          </label>
          <label class="filter-item">
            <span>核对页范围</span>
            <input v-model="checkRange" data-testid="check-range" placeholder="如 1-8" />
          </label>
          <label class="filter-item">
            <span>核对人</span>
            <input v-model="checker" data-testid="checker" placeholder="校勘人员" />
          </label>
          <button class="btn primary" type="button" data-testid="check-range-submit" @click="runMissingCheck">
            核对缺页范围
          </button>
        </div>

        <div v-if="checkReceipt" class="receipt" data-testid="missing-range-receipt">
          <h4>缺页范围回执 {{ checkReceipt.回执编号 }}</h4>
          <p>{{ checkReceipt.古籍编号 }}·{{ checkReceipt.册次 }}册 {{ checkReceipt.页范围 }} · {{ checkReceipt.核对时间 }}</p>
          <ul class="reason-list">
            <li data-testid="receipt-physical">实物缺页：{{ formatPages(checkReceipt.实物缺页) }}（{{ checkReceipt.实物缺页.length }}页）</li>
            <li data-testid="receipt-unscanned">未扫描：{{ formatPages(checkReceipt.未扫描) }}（{{ checkReceipt.未扫描.length }}页）</li>
            <li data-testid="receipt-illegible">图像不可辨：{{ formatPages(checkReceipt.图像不可辨) }}（{{ checkReceipt.图像不可辨.length }}页）</li>
            <li data-testid="receipt-readable">实际可校勘页：{{ formatPages(checkReceipt.可校勘页) }}</li>
          </ul>
        </div>

        <div class="rescan-form">
          <label class="filter-item">
            <span>补扫页（可填 5-8 或 5,8）</span>
            <input v-model="rescanPages" data-testid="rescan-pages" placeholder="如 4,8" />
          </label>
          <button class="btn" type="button" data-testid="rescan-submit" @click="submitRescanPages">提交补扫</button>
        </div>

        <div v-if="rescanRows.length" class="rescan-list" data-testid="rescan-list">
          <div v-for="rescan in rescanRows" :key="rescan.id" class="task-row">
            <span>
              补扫单 {{ rescan.id }}：第 {{ formatPages(rescan.页号列表) }} 页 · {{ rescan.status }}
              <template v-if="rescan.回执">
                · 回执 {{ rescan.回执.回执编号 }} · 实际补入 {{ formatPages(rescan.回执.实际补入页) }}
                <template v-if="rescan.回执.无法补扫页.length">
                  · 无法补扫 {{ rescan.回执.无法补扫页.map((item) => `第${item.页号}页(${item.原因})`).join('、') }}
                </template>
              </template>
            </span>
            <button
              v-if="rescan.status !== '已确认'"
              class="btn primary"
              type="button"
              :data-testid="`rescan-confirm-${rescan.id}`"
              @click="confirmRescanRow(rescan.id)"
            >
              确认补扫
            </button>
          </div>
        </div>
      </div>
    </section>

    <section class="panel" aria-label="版本比对结论确认" data-testid="version-diff-panel">
      <header class="panel-head">
        <h3>4. 版本比对页确认实际校勘结论</h3>
        <span class="panel-hint">按覆盖回执确认，补扫不覆盖已完成事实</span>
      </header>
      <div class="panel-body">
        <div class="application-row">
          <label class="filter-item">
            <span>版本比对记录</span>
            <select v-model.number="versionDiffId" data-testid="version-diff-select">
              <option :value="null">请选择比对记录</option>
              <option v-for="row in versionRows" :key="row.id" :value="row.id">
                记录 {{ row.id }} · {{ row.古籍编号 }} · {{ row.对照版本 }}
              </option>
            </select>
          </label>
          <label class="filter-item">
            <span>实际校勘页</span>
            <input v-model="usedPagesText" data-testid="used-pages" placeholder="留空则取覆盖回执全部页" />
          </label>
          <button class="btn primary" type="button" data-testid="collation-confirm-submit" @click="confirmVersionDiff">
            确认校勘结论
          </button>
        </div>
        <div v-if="collationResult" class="receipt" data-testid="collation-confirm-result">
          <h4>校勘结论已按覆盖回执确认</h4>
          <p>覆盖回执 {{ collationResult.coverage_receipt_id }} · {{ collationResult.覆盖范围 }}</p>
          <p>实际校勘页：{{ formatPages(collationResult.实际校勘页) }}</p>
          <p class="panel-hint">页图：{{ resultImageText }}</p>
        </div>
      </div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { listEntries } from '@/api/backend-service'
import {
  checkMissingRange,
  claimTask,
  confirmCollation,
  confirmCoverage,
  confirmRescan,
  createApplication,
  listApplications,
  listRescans,
  loadWorkbench as fetchWorkbench,
  parsePageNumbers,
  submitRescan,
  type Application,
  type CheckReceipt,
  type CollationResult,
  type CoverageReceipt,
  type Rescan,
  type Workbench,
} from '@/api/collation'
import type { EntryRow } from '@/data/types'

const applications = ref<Application[]>([])
const selectedApplicationId = ref<number | null>(null)
const workbench = ref<Workbench | null>(null)
const selectedPages = ref<number[]>([])
const coverageReceipt = ref<CoverageReceipt | null>(null)
const batches = ref<EntryRow[]>([])
const batchId = ref<number | null>(null)
const checkRange = ref('1-8')
const checker = ref('校勘人员')
const checkReceipt = ref<CheckReceipt | null>(null)
const rescanPages = ref('')
const rescanRows = ref<Rescan[]>([])
const versionRows = ref<EntryRow[]>([])
const versionDiffId = ref<number | null>(null)
const usedPagesText = ref('')
const collationResult = ref<CollationResult | null>(null)
const errorMessage = ref('')
const notice = ref('')
const newApplication = ref({ 古籍编号: 'BK-0003', 册次: '甲', 页范围: '1-8' })
const currentBook = computed(() => workbench.value?.原申请?.古籍编号 ?? '')
const batchForApplication = computed(() => {
  if (!currentBook.value) return null
  const volume = workbench.value?.原申请?.册次 ?? '全册'
  return batches.value.find(
    (row) => String(row.古籍编号) === currentBook.value && String(row.册次 ?? '全册') === volume,
  )?.id ?? null
})
const coverageImageText = computed(() => {
  const receipt = coverageReceipt.value
  if (!receipt) return '—'
  return receipt.有效覆盖页
    .map((page) => `第${page}页=${receipt.页图[String(page)] || '—'}`)
    .join('；')
})
const resultImageText = computed(() => {
  const result = collationResult.value
  if (!result) return '—'
  return result.实际校勘页
    .map((page) => `第${page}页=${result.页图[String(page)] || '—'}`)
    .join('；')
})

function formatPages(pages: number[] | undefined): string {
  if (!pages || !pages.length) return '无'
  return pages.map((page) => `第${page}页`).join('、')
}

function setNotice(message: string) {
  notice.value = message
  errorMessage.value = ''
}

function setError(error: unknown) {
  errorMessage.value = error instanceof Error ? error.message : String(error)
  notice.value = ''
}

async function reloadAll() {
  try {
    const [apps, batchPage, versionPage] = await Promise.all([
      listApplications(),
      listEntries('scan_batch'),
      listEntries('version_diff'),
    ])
    applications.value = apps.items
    batches.value = batchPage.items
    versionRows.value = versionPage.items
    if (!batchId.value && batches.value.length) {
      batchId.value = batches.value[0].id
    }
    if (selectedApplicationId.value) await loadWorkbench()
  } catch (error) {
    setError(error)
  }
}

async function loadWorkbench() {
  if (!selectedApplicationId.value) return
  try {
    const payload = await fetchWorkbench({ application_id: selectedApplicationId.value })
    workbench.value = payload
    coverageReceipt.value = null
    selectedPages.value = [...(payload.可继续办理页 ?? [])]
    if (payload.原申请) {
      checkRange.value = payload.原申请.页范围
      // 缺页核对固定回到这次申请所属的扫描批，不能只看界面上选中的批次。
      if (batchForApplication.value) batchId.value = batchForApplication.value
      await loadRescans()
    }
    collationResult.value = null
  } catch (error) {
    setError(error)
  }
}

async function submitApplication() {
  try {
    const result = await createApplication({
      古籍编号: newApplication.value.古籍编号,
      册次: newApplication.value.册次,
      页范围: newApplication.value.页范围,
      申请人: '校勘人员',
    })
    if (!result.ok) throw new Error(result.message)
    setNotice(result.message)
    const apps = await listApplications()
    applications.value = apps.items
    selectedApplicationId.value = result.entry?.id ?? selectedApplicationId.value
    await loadWorkbench()
  } catch (error) {
    setError(error)
  }
}

async function confirmCoveragePages() {
  if (!selectedApplicationId.value) return
  if (!selectedPages.value.length) {
    setError(new Error('请先选定实际可辨页'))
    return
  }
  try {
    const result = await confirmCoverage(selectedApplicationId.value, {
      选中页: selectedPages.value,
      确认人: '校勘人员',
    })
    if (!result.entry) throw new Error(result.message)
    coverageReceipt.value = result.entry
    setNotice(result.message)
    const previous = result.entry
    await loadWorkbench()
    coverageReceipt.value = previous
  } catch (error) {
    setError(error)
  }
}

async function runMissingCheck() {
  if (!batchId.value) {
    setError(new Error('请选择扫描批'))
    return
  }
  try {
    const result = await checkMissingRange(batchId.value, {
      页范围: checkRange.value,
      核对人: checker.value,
    })
    if (!result.entry) throw new Error(result.message)
    checkReceipt.value = result.entry
    setNotice(result.message)
    await loadRescans()
  } catch (error) {
    setError(error)
  }
}

async function loadRescans() {
  if (!batchId.value) return
  try {
    const payload = await listRescans(batchId.value)
    rescanRows.value = payload.items
  } catch (error) {
    setError(error)
  }
}

async function submitRescanPages() {
  if (!batchId.value) {
    setError(new Error('请选择扫描批'))
    return
  }
  const pages = parsePageNumbers(rescanPages.value)
  if (!pages.length) {
    setError(new Error('请填写补扫页号'))
    return
  }
  try {
    const result = await submitRescan(batchId.value, { 页号列表: pages, 提交人: '扫描员' })
    if (!result.entry) throw new Error(result.message)
    setNotice(result.message)
    await loadRescans()
  } catch (error) {
    setError(error)
  }
}

async function confirmRescanRow(rescanId: number) {
  if (!batchId.value) return
  try {
    const result = await confirmRescan(batchId.value, rescanId, { 确认人: '扫描员' })
    if (!result.entry) throw new Error(result.message)
    setNotice(result.message)
    await loadRescans()
    if (selectedApplicationId.value) await loadWorkbench()
  } catch (error) {
    setError(error)
  }
}

async function claim(taskId: number) {
  try {
    const result = await claimTask(taskId, { 领取人: '校勘人员' })
    if (!result.ok) throw new Error(result.message)
    setNotice(result.message)
    await loadWorkbench()
  } catch (error) {
    setError(error)
  }
}

async function confirmVersionDiff() {
  if (!versionDiffId.value) {
    setError(new Error('请选择版本比对记录'))
    return
  }
  if (!selectedApplicationId.value) {
    setError(new Error('请先选定校勘申请'))
    return
  }
  try {
    const result = await confirmCollation(versionDiffId.value, {
      application_id: selectedApplicationId.value,
      实际校勘页: parsePageNumbers(usedPagesText.value),
      校勘人: '校勘人员',
      ...(coverageReceipt.value ? { coverage_receipt_id: coverageReceipt.value.回执编号 } : {}),
    })
    if (!result.entry) throw new Error(result.message)
    collationResult.value = result.entry
    setNotice(result.message)
    await loadWorkbench()
    collationResult.value = result.entry
    await reloadAll()
  } catch (error) {
    setError(error)
  }
}

onMounted(reloadAll)
</script>
