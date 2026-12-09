import type { ChatCommand } from '../services/commandApi'

export function slashQuery(input: string): string | null {
  if (/[\r\n]/.test(input)) return null
  const match = /^\/(?:skill(?:\s+([\p{L}\p{N}_:-]*))?|([\p{L}\p{N}_-]*))$/u.exec(input)
  return match ? (match[1] ?? match[2] ?? '').toLowerCase() : null
}

export function matchingCommands(commands: ChatCommand[], query: string): ChatCommand[] {
  return commands.filter(command => `${command.name} ${command.title} ${command.command}`.toLowerCase().includes(query))
}
