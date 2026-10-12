import { Hammer, X } from 'lucide-react'
import type { ChatSkill } from '../types'

export function SkillTag({ skill, onRemove, disabled }: { skill: ChatSkill; onRemove?: () => void; disabled?: boolean }) {
  return <span className={`inline-flex max-w-full items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-foreground ${onRemove ? 'bg-primary/10' : 'bg-background/90'}`}>
    <Hammer className="h-3.5 w-3.5 shrink-0" /><span className="truncate">{skill.title}</span>
    {onRemove && <button type="button" disabled={disabled} aria-label={`移除${skill.title}`} onClick={onRemove}
      className="rounded p-0.5 hover:bg-primary/15 disabled:opacity-50"><X className="h-3 w-3" /></button>}
  </span>
}
