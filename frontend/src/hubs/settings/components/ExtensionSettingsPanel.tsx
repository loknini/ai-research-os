import SkillManager from '../SkillManager'
import PersonalSkillManager from '../PersonalSkillManager'
import MemoryManager from '../MemoryManager'
import { useAppStore } from '@/stores/appStore'
import { useEffect, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import type { SettingsController } from '../hooks/useSettingsController'

interface PanelProps { settings: SettingsController }

export function ExtensionSettingsPanel({ settings }: PanelProps) {
  const { activeTab } = settings
  const spaceKey = useAppStore(state => state.spaceKey)
  const previousSpace = useRef(spaceKey)
  const location = useLocation()
  const navigate = useNavigate()
  useEffect(() => {
    const switched = previousSpace.current !== spaceKey
    previousSpace.current = spaceKey
    if (!switched) return
    const search = new URLSearchParams(location.search)
    if (!search.has('skill')) return
    search.delete('skill')
    search.delete('version')
    if (search.has('space')) search.set('space', spaceKey)
    navigate({ pathname: location.pathname, search: search.toString(), hash: location.hash }, { replace: true })
  }, [spaceKey, location, navigate])
  return (
    <>
          {/* ============ 扩展能力 ============ */}
          {activeTab === 'extensions' && (<>
          {/* 技能管理 */}
          <PersonalSkillManager key={spaceKey} />
          <SkillManager />

          {/* 长期记忆 */}
          <MemoryManager />

          </>)}
    </>
  )
}
