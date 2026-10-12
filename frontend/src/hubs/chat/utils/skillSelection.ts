import type { ChatSkill, Message } from '../types'

export function messageSkill(message?: Message): ChatSkill | null {
  const skill = message?.role === 'user' ? message.metadata?.skill : null
  if (!skill || typeof skill.name !== 'string' || !skill.name) return null
  return { name: skill.name, title: typeof skill.title === 'string' ? skill.title : skill.name }
}
