import { ArrowLeft } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Button } from '@/components/ui/button'

export function ReturnToChat({ conversationId }: { conversationId: string | null }) {
  if (!conversationId) return null
  return <Button asChild variant="outline" size="sm">
    <Link to={'/chat?' + new URLSearchParams({ conv: conversationId })}>
      <ArrowLeft aria-hidden="true" className="mr-1.5 h-4 w-4" />返回对话
    </Link>
  </Button>
}
