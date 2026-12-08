import apiClient from './client'

export interface CaseProgress {
  total_steps: number
  completed_steps: number
  pending_steps: number
  status_color: string
  estimated_completion_minutes: number
  issues: Array<{ step: string; issue: string; waiting_count: number }>
}

export interface TodayCase {
  id: number
  patient_id: number
  patient_name: string
  enterprise_name: string | null
  position: string | null
  planned_date: string | null
  status: string
  status_color: string
  status_text: string
  progress: CaseProgress
  started_at: string | null
  completed_at: string | null
}

export interface RouteStep {
  id: number
  step_order: number
  step_type: string
  specialist_role: string
  cabinet: string | null
  status: string
  started_at: string | null
  completed_at: string | null
}

export const registrarApi = {
  getTodayCases: async (statusFilter?: string): Promise<TodayCase[]> => {
    const params = statusFilter ? { status_filter: statusFilter } : {}
    const response = await apiClient.get<TodayCase[]>('/registrar/today-cases', { params })
    return response.data
  },

  getCaseRoute: async (caseId: number): Promise<{ case_id: number; patient_name: string; steps: RouteStep[] }> => {
    const response = await apiClient.get(`/registrar/cases/${caseId}/route`)
    return response.data
  },

  startCase: async (caseId: number): Promise<{ message: string; case_id: number }> => {
    const response = await apiClient.post(`/registrar/cases/${caseId}/start`)
    return response.data
  },
}