import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import type { KeyboardEvent, RefObject } from 'react'
import { useAppStore } from '@/stores/appStore'
import { fetchChatCommands } from '../services/commandApi'
import type { ChatCommand } from '../services/commandApi'
import type { ChatSkill } from '../types'
import { matchingCommands, slashQuery } from '../utils/slashCommands'

type InputElement = HTMLInputElement | HTMLTextAreaElement

export function useSlashCommands<T extends InputElement>({ input, setInput, inputRef, conversationId, expertSignature, disabled, selectedSkill, setSelectedSkill }: {
  input: string
  setInput: (value: string) => void
  inputRef: RefObject<T>
  conversationId?: string | null
  expertSignature?: string
  disabled?: boolean
  selectedSkill?: ChatSkill | null
  setSelectedSkill?: (skill: ChatSkill | null) => void
}) {
  const listId = useId()
  const spaceKey = useAppStore(state => state.spaceKey)
  const [focused, setFocused] = useState(false)
  const [dismissedInput, setDismissedInput] = useState<string | null>(null)
  const [commands, setCommands] = useState<ChatCommand[]>([])
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading')
  const [activeIndex, setActiveIndex] = useState(0)
  const [localSelection, setLocalSelection] = useState<ChatSkill | null>(null)
  const selection = selectedSkill === undefined ? localSelection : selectedSkill
  const setSelection = setSelectedSkill ?? setLocalSelection
  const pendingSelection = useRef<{ template: string; caret: number } | null>(null)
  const query = slashQuery(input)
  const open = focused && !disabled && query !== null && dismissedInput !== input
  const matches = matchingCommands(commands, query ?? '')
  const selectedIndex = Math.min(activeIndex, Math.max(0, matches.length - 1))
  const draft = commands.find(command => input.startsWith(`${command.command} `))
  const needsArgument = !!selection && !input.trim() || !!draft && input.trim() === draft.template

  useEffect(() => { setSelection(null) }, [conversationId, expertSignature, spaceKey, setSelection])

  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    setStatus('loading')
    setCommands([])
    fetchChatCommands(conversationId, controller.signal).then(items => {
      if (!controller.signal.aborted) { setCommands(items); setStatus('ready') }
    }).catch(() => { if (!controller.signal.aborted) setStatus('error') })
    return () => controller.abort()
  }, [open, conversationId, expertSignature, spaceKey])

  useEffect(() => { setActiveIndex(0); setDismissedInput(null) }, [input])
  useEffect(() => {
    if (open) document.getElementById(`${listId}-${selectedIndex}`)?.scrollIntoView({ block: 'nearest' })
  }, [open, listId, selectedIndex])
  useLayoutEffect(() => {
    const pending = pendingSelection.current
    if (!pending) return
    pendingSelection.current = null
    if (input !== pending.template || !inputRef.current) return
    inputRef.current.focus()
    inputRef.current.setSelectionRange(pending.caret, pending.caret)
  }, [input, inputRef])

  const choose = (command: ChatCommand) => {
    pendingSelection.current = { template: '', caret: 0 }
    setSelection({ name: command.name, title: command.title })
    setInput('')
    setDismissedInput('')
  }
  const onKeyDown = (event: KeyboardEvent<T>): boolean => {
    if (event.nativeEvent.isComposing || event.keyCode === 229) return false
    if (event.key === 'Backspace' && !input && selection) {
      event.preventDefault(); setSelection(null); return true
    }
    if (needsArgument && event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); return true }
    if (!open) return false
    if (event.key === 'Escape') {
      event.preventDefault(); setDismissedInput(input); return true
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (matches.length) setActiveIndex((selectedIndex + (event.key === 'ArrowDown' ? 1 : -1) + matches.length) % matches.length)
      return true
    }
    if ((event.key === 'Enter' && !event.shiftKey) || (event.key === 'Tab' && !event.shiftKey)) {
      if (event.key === 'Tab' && !matches.length) return false
      event.preventDefault()
      if (matches[selectedIndex]) choose(matches[selectedIndex])
      return true
    }
    return false
  }
  return {
    open, matches, status, selectedIndex, choose, listId, onKeyDown, needsArgument,
    selectedSkill: selection,
    removeSkill: () => { setSelection(null); inputRef.current?.focus() },
    placeholder: selection?.name === 'arxiv_reader' ? '输入论文关键词、标题、arXiv ID 或链接…'
      : selection?.name === 'web_search' ? '输入搜索问题或网页链接…'
        : selection ? '输入要用此技能完成的任务…' : undefined,
    onFocus: () => { setFocused(true); setDismissedInput(null) },
    onBlur: () => setFocused(false),
    inputAttributes: {
      'aria-label': '聊天消息',
      role: 'combobox',
      'aria-autocomplete': 'list' as const,
      'aria-controls': open ? listId : undefined,
      'aria-expanded': open,
      'aria-activedescendant': open && matches.length ? `${listId}-${selectedIndex}` : undefined,
    },
  }
}
