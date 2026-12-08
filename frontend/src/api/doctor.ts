import apiClient from './client'

export interface QueueItem {
  step_id: number
  case_id: number
  patient_id: number
  patient_name: string
  enterprise_name: string | null
  position: string | null
  step_status: string
  cabinet: string | null
}

export interface FormField {
  id: string
  type: string
  label: string
  required?: boolean
  placeholder?: string
  unit?: string
  options?: string[]
  fields?: FormField[]
}

export const doctorApi = {
  getMyQueue: async (): Promise<QueueItem[]> => {
    const response = await apiClient.get<QueueItem[]>('/doctor/my-queue')
    return response.data
  },

  getPatientFullCard: async (patientId: number): Promise<any> => {
    const response = await apiClient.get(`/doctor/patient/${patientId}/full-card`)
    return response.data
  },

  getFormTemplate: async (doctorRole: string): Promise<{ id: number; name: string; fields_schema: FormField[] }> => {
    const response = await apiClient.get(`/doctor/form-template/${doctorRole}`)
    return response.data
  },

  saveExamination: async (
    patientId: number,
    doctorRole: string,
    examinationData: any,
    routeStepId?: number
  ): Promise<{ message: string; record_id: number }> => {
    const response = await apiClient.post('/doctor/examination', {
      patient_id: patientId,
      doctor_role: doctorRole,
      examination_data: examinationData,
      route_step_id: routeStepId,
    })
    return response.data
  },
}