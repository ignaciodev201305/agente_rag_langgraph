// Layout: barra lateral (historial), encabezado y panel de chat con sus adjuntos.
import { useCallback, useRef, useState } from 'react'
import { ChatPanel } from '@/components/ChatPanel'
import { NewChatIcon, PanelLeftIcon } from '@/components/icons'
import { Sidebar } from '@/components/Sidebar'
import { ThreadList } from '@/components/ThreadList'
import { Button } from '@/components/ui/button'
import { useChat } from '@/hooks/useChat'
import { useDocuments } from '@/hooks/useDocuments'
import { useMediaQuery } from '@/hooks/useMediaQuery'
import { useThreads } from '@/hooks/useThreads'

export default function App() {
  const threads = useThreads()
  const chat = useChat(threads.refresh)
  const docs = useDocuments(chat.state.threadId, chat.ensureThreadId)
  const mobile = useMediaQuery('(max-width: 767px)')
  const [desktopOpen, setDesktopOpen] = useState(true)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const toggleRef = useRef<HTMLButtonElement>(null)

  const sidebarOpen = mobile ? drawerOpen : desktopOpen
  const drawerShown = mobile && drawerOpen

  const closeSidebar = useCallback(() => {
    if (mobile) return setDrawerOpen(false)
    setDesktopOpen(false)
    // El botón que tenía el foco desaparece: se lo pasa al que vuelve a abrir la barra.
    requestAnimationFrame(() => toggleRef.current?.focus())
  }, [mobile])

  function openSidebar() {
    if (mobile) setDrawerOpen(true)
    else setDesktopOpen(true)
  }

  function newChat() {
    chat.reset()
    setDrawerOpen(false)
  }

  return (
    <div className="flex h-dvh overflow-hidden">
      <Sidebar mobile={mobile} open={sidebarOpen} onClose={closeSidebar} triggerRef={toggleRef}>
        <ThreadList
          items={threads.items}
          currentId={chat.state.threadId}
          error={threads.error}
          hasMore={threads.hasMore}
          onOpen={(id) => {
            setDrawerOpen(false)
            void chat.openThread(id)
          }}
          onNew={newChat}
          onLoadMore={() => void threads.loadMore()}
        />
      </Sidebar>

      <div className="flex min-w-0 flex-1 flex-col" inert={drawerShown}>
        <header className="flex h-14 shrink-0 items-center gap-1 px-3">
          {!sidebarOpen && (
            <>
              <Button
                ref={toggleRef}
                variant="ghost"
                size="icon"
                aria-label={mobile ? 'Abrir menú' : 'Mostrar barra lateral'}
                title={mobile ? 'Abrir menú' : 'Mostrar barra lateral'}
                aria-expanded={false}
                aria-controls="sidebar"
                onClick={openSidebar}
              >
                <PanelLeftIcon className="size-5" />
              </Button>
              <Button
                variant="ghost"
                size="icon"
                aria-label="Nueva conversación"
                title="Nueva conversación"
                onClick={newChat}
              >
                <NewChatIcon className="size-5" />
              </Button>
            </>
          )}
          <h1 className="px-2 text-lg font-medium">Agente RAG</h1>
        </header>
        <ChatPanel
          state={chat.state}
          loadingThread={chat.loadingThread}
          docs={docs}
          onSend={(q, m, s) => void chat.send(q, m, s)}
          onAbort={chat.abort}
        />
      </div>
    </div>
  )
}
