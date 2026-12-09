import { apiRequest, requestJson } from '@/services/api'
import type { ToolCapability } from '@/types'
import type { ExpertConfig, ExpertSnapshot, ExpertTemplate } from '../types'

export async function fetchChatCapabilities(signal?: AbortSignal): Promise<ToolCapability[]> {
  const { tools } = await requestJson<{ tools: ToolCapability[] }>('/api/chat/capabilities', { signal })
  return tools
}

async function request(path: string, method = 'GET', body?: unknown) {
  const response = await apiRequest(`/api/conversations${path}`, {
    method,
    ...(body !== undefined ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}),
  })
  const data = await response.json()
  if (!response.ok || !data.success) throw new Error(data.message || '专家配置操作失败')
  return data
}

export async function fetchExpertTemplates(): Promise<ExpertTemplate[]> {
  return (await request('/expert-templates')).templates
}

export async function saveExpertTemplate(config: ExpertConfig, id?: string): Promise<ExpertTemplate> {
  return (await request(`/expert-templates${id ? `/${encodeURIComponent(id)}` : ''}`, id ? 'PUT' : 'POST', config)).template
}

export async function deleteExpertTemplate(id: string): Promise<void> {
  await request(`/expert-templates/${encodeURIComponent(id)}`, 'DELETE')
}

export async function saveConversationExpert(id: string, config: ExpertConfig, templateId?: string): Promise<ExpertSnapshot> {
  return (await request(`/${encodeURIComponent(id)}/expert`, 'PUT', { config, templateId: templateId || null })).expert
}
