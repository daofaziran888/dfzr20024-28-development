/** 校勘覆盖相关接口：缺页核对、覆盖回执、补扫与工作台。 */

import { request } from './client'

export type LedgerPage = {
  id: number
  古籍编号: string
  册次: string
  页号: number
  实物状态: string
  扫描状态: string
  图像状态: string
  页图?: string
  原因类别?: string
  可校勘?: boolean
  原因说明?: string
}

export type CheckPage = {
  页号: number
  原因: string
  原因明细: string[]
  可校勘: boolean
  说明: string
  页图: string
  实物状态?: string
  扫描状态?: string
  图像状态?: string
}

export type CheckReceipt = {
  回执编号: string
  扫描批: number
  古籍编号: string
  册次: string
  页范围: string
  范围页数: number
  可校勘页: number[]
  实物缺页: number[]
  未扫描: number[]
  图像不可辨: number[]
  逐页核对: CheckPage[]
  核对人: string
  核对时间: string
}

export type Application = {
  id: number
  古籍编号: string
  册次: string
  起页: number
  止页: number
  页范围: string
  申请人: string
  申请时间: string
  status: string
  申请时可校勘页: number[]
  申请时无法校勘: Record<string, number[]>
}

export type CoverageReceipt = {
  回执编号: string
  覆盖范围: string
  确认人: string
  确认时间: string
  有效覆盖页: number[]
  有效覆盖页数: number
  本次新增有效页: number[]
  未纳入页: { 页号: number; 原因: string; 说明: string; 原因明细: string[] }[]
  页图: Record<string, string>
  页状态快照: Record<string, Record<string, string>>
}

export type CollationResult = {
  id: number
  application_id: number
  version_diff_id: number
  coverage_receipt_id: string
  覆盖范围: string
  实际校勘页: number[]
  实际校勘页数: number
  页图: Record<string, string>
  校勘结论: string
  校勘人: string
  完成时间: string
  status: string
}

export type FollowUpTask = {
  id: number
  application_id: number
  页号列表: number[]
  页数: number
  来源: string
  status: string
  领取人: string
}

export type Workbench = {
  原申请: Application | null
  申请状态?: string
  可校勘页: number[]
  可校勘页数?: number
  可继续办理页: number[]
  可继续办理页数?: number
  无法校勘页: CheckPage[]
  无法校勘页数?: number
  原因分类: Record<string, number[]>
  空态: { 类型: string; 说明: string } | null
  覆盖回执: { 回执编号: string; 回执: CoverageReceipt }[]
  累计有效覆盖页: number[]
  完成结果: CollationResult[]
  已实际校勘页: number[]
  待办: FollowUpTask[]
  后续校勘责任: FollowUpTask[]
  页级账本: CheckPage[]
}

export type Rescan = {
  id: number
  扫描批: number
  页号列表: number[]
  提交人: string
  提交时间: string
  status: string
  回执: {
    回执编号: string
    实际补入页: number[]
    实际补入页数: number
    无法补扫页: { 页号: number; 原因: string; 说明: string }[]
  } | null
}

type ActionResult = { ok: boolean; message: string; entry?: any }

async function post(path: string, values: Record<string, unknown> = {}): Promise<ActionResult> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

async function get<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) {
    const detail = await response.json().catch(() => ({ detail: '接口读取失败' }))
    throw new Error(detail.detail ?? `接口返回 ${response.status}`)
  }
  return (await response.json()) as T
}

export const listLedger = (book?: string, volume?: string) => {
  const query = new URLSearchParams()
  if (book) query.set('book', book)
  if (volume) query.set('volume', volume)
  return get<{ items: LedgerPage[]; total: number }>(`/api/collation/ledger?${query}`)
}

export const listApplications = () =>
  get<{ items: Application[]; total: number }>('/api/collation/applications')

export const createApplication = (values: Record<string, unknown>) =>
  post('/api/collation/applications', values)

export const loadWorkbench = (params: { application_id?: number; book?: string; volume?: string }) => {
  const query = new URLSearchParams()
  if (params.application_id) query.set('application_id', String(params.application_id))
  if (params.book) query.set('book', params.book)
  if (params.volume) query.set('volume', params.volume)
  return get<Workbench>(`/api/collation/workbench?${query}`)
}

export const checkMissingRange = (batchId: number, values: Record<string, unknown>) =>
  post(`/api/scan_batch/${batchId}/missing-range/check`, values)

export const confirmCoverage = (applicationId: number, values: Record<string, unknown>) =>
  post(`/api/collation/applications/${applicationId}/coverage`, values)

export const submitRescan = (batchId: number, values: Record<string, unknown>) =>
  post(`/api/scan_batch/${batchId}/rescans`, values)

export const confirmRescan = (batchId: number, rescanId: number, values: Record<string, unknown>) =>
  post(`/api/scan_batch/${batchId}/rescans/${rescanId}/confirm`, values)

export const listRescans = (batchId: number) =>
  get<{ items: Rescan[]; total: number }>(`/api/scan_batch/${batchId}/rescans`)

export const confirmCollation = (versionDiffId: number, values: Record<string, unknown>) =>
  post(`/api/version_diff/${versionDiffId}/collation-confirm`, values)

export const listTasks = (status?: string) =>
  get<{ items: FollowUpTask[]; total: number }>(
    `/api/collation/tasks${status ? `?status=${encodeURIComponent(status)}` : ''}`,
  )

export const claimTask = (taskId: number, values: Record<string, unknown>) =>
  post(`/api/collation/tasks/${taskId}/claim`, values)

export function parsePageNumbers(text: string): number[] {
  const numbers: number[] = []
  for (const piece of text.split(/[,，、\s]+/).filter(Boolean)) {
    const match = piece.replace(/第|页/g, '').split(/[-~～—–－]/)
    if (match.length === 2) {
      const start = Number(match[0])
      const end = Number(match[1])
      if (Number.isInteger(start) && Number.isInteger(end) && start <= end) {
        for (let page = start; page <= end; page += 1) numbers.push(page)
      }
    } else {
      const value = Number(match[0])
      if (Number.isInteger(value)) numbers.push(value)
    }
  }
  return [...new Set(numbers)].sort((a, b) => a - b)
}
