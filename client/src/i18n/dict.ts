import type { TodoStatus } from '@/api/types'

export type Locale = 'en' | 'es'

export interface Messages {
  appName: string
  language: {
    label: string
    switchTo: string
  }
  sidebar: {
    openMenu: string
    showSidebar: string
    closeMenu: string
    hideSidebar: string
    menuAria: string
    sidebarAria: string
    newChat: string
    history: string
    noThreads: string
    loadMore: string
  }
  chat: {
    greeting: string
    subtitle: string
    suggestionsAria: string
    suggestions: readonly [string, string, string]
    disclaimer: string
    scrollToBottom: string
    dismissWarning: string
  }
  composer: {
    inputLabel: string
    placeholder: string
    dropPlaceholder: string
    stop: string
    send: string
    sendTitle: string
  }
  attachments: {
    attachAria: string
    attachTitle: (maxFiles: number, maxMb: number) => string
    listAria: string
    all: string
    allAria: string
    allTitle: string
    searchIn: (source: string) => string
    excludeFile: string
    includeFile: string
    remove: string
    removeAria: (source: string) => string
    processing: string
  }
  deleteDialog: {
    title: string
    bodyBefore: string
    bodyAfter: string
    confirm: string
    cancel: string
  }
  mode: {
    legend: string
    fast: string
    fastHint: string
    deep: string
    deepHint: string
  }
  progress: {
    thinking: string
    tools: Record<string, string>
    subagents: Record<string, string>
    todoStatus: Record<TodoStatus, string>
  }
  message: {
    youPrefix: string
    agentPrefix: string
    scopePrefix: string
    incomplete: string
    truncated: string
    unsourced: string
    downloadReport: string
    wordDocument: string
    copy: string
    copied: string
    copyAria: string
    copiedAria: string
    costLabel: (cost: string, tokens: number, searches: number) => string
  }
  citation: {
    eyebrow: string
    page: (page: number) => string
    closeAria: string
    staleNotice: string
    prev: string
    prevAria: string
    next: string
    nextAria: string
  }
  context: {
    ariaLabel: string
    tokensOf: (tokens: string, window: string) => string
    summaryAt: (summaryAt: string) => string
    summarized: string
  }
  numberLocale: string
}

export const DICT: Record<Locale, Messages> = {
  en: {
    appName: 'RAG Agent',
    language: {
      label: 'Language',
      switchTo: 'Switch to Spanish',
    },
    sidebar: {
      openMenu: 'Open menu',
      showSidebar: 'Show sidebar',
      closeMenu: 'Close menu',
      hideSidebar: 'Hide sidebar',
      menuAria: 'Menu',
      sidebarAria: 'Sidebar',
      newChat: 'New chat',
      history: 'History',
      noThreads: 'No conversations yet.',
      loadMore: 'Load more',
    },
    chat: {
      greeting: 'Hi, how can I help?',
      subtitle:
        'Attach PDF or DOCX files with the paperclip and ask about them or the web. Ask for a DOCX report anytime.',
      suggestionsAria: 'Suggestions',
      suggestions: [
        'Summarize the files I attached',
        'Search the web for the latest LangGraph news',
        'What topics do my files cover?',
      ],
      disclaimer: 'The agent can make mistakes. Verify important information.',
      scrollToBottom: 'Scroll to bottom',
      dismissWarning: 'Dismiss notice',
    },
    composer: {
      inputLabel: 'Write your question',
      placeholder: 'Ask anything',
      dropPlaceholder: 'Drop files to attach them',
      stop: 'Stop',
      send: 'Send',
      sendTitle: 'Send (Enter)',
    },
    attachments: {
      attachAria: 'Attach PDF or DOCX',
      attachTitle: (maxFiles, maxMb) => `Attach PDF or DOCX (up to ${maxFiles} files, ${maxMb} MB each)`,
      listAria: 'Attached files',
      all: 'All',
      allAria: 'All files',
      allTitle: 'Search across all files',
      searchIn: (source) => `Search in ${source}`,
      excludeFile: 'Exclude this file from search',
      includeFile: 'Include this file in search',
      remove: 'Remove',
      removeAria: (source) => `Remove ${source}`,
      processing: 'Processing…',
    },
    deleteDialog: {
      title: 'Remove this file?',
      bodyBefore: 'This will remove ',
      bodyAfter: ' from this conversation. This action cannot be undone.',
      confirm: 'Remove',
      cancel: 'Cancel',
    },
    mode: {
      legend: 'Response mode',
      fast: 'Fast',
      fastHint: 'Direct answer',
      deep: 'Deep',
      deepHint: 'In-depth research with subagents',
    },
    progress: {
      thinking: 'Thinking…',
      tools: {
        buscar_documentos: 'Searching your documents',
        buscar_web: 'Searching the web',
      },
      subagents: {
        investigador_docs: 'Document researcher',
        investigador_web: 'Web researcher',
        redactor: 'Writer',
      },
      todoStatus: {
        pending: 'pending',
        in_progress: 'in progress',
        completed: 'completed',
      },
    },
    message: {
      youPrefix: 'You: ',
      agentPrefix: 'Agent: ',
      scopePrefix: 'Scope: ',
      incomplete: 'The response was incomplete.',
      truncated: 'Truncated response: usage limit reached and the answer may be incomplete.',
      unsourced:
        'This response does not cite your documents or web sources: verify it before relying on it.',
      downloadReport: 'Download report (DOCX)',
      wordDocument: 'Word document',
      copy: 'Copy',
      copied: 'Copied',
      copyAria: 'Copy response',
      copiedAria: 'Response copied',
      costLabel: (cost, tokens, searches) =>
        `Cost: $${cost} · ${tokens} tokens · ${searches} ${searches === 1 ? 'search' : 'searches'}`,
    },
    citation: {
      eyebrow: 'Cited evidence',
      page: (page) => `Page ${page}`,
      closeAria: 'Close evidence',
      staleNotice:
        'This citation belongs to an older version or a document that was removed from the thread.',
      prev: 'Previous',
      prevAria: 'Previous citation',
      next: 'Next',
      nextAria: 'Next citation',
    },
    context: {
      ariaLabel: 'Agent context',
      tokensOf: (tokens, window) => `${tokens} of ${window} context tokens`,
      summaryAt: (summaryAt) => `history summarizes at ${summaryAt}`,
      summarized: 'older history has been summarized (recent messages are kept)',
    },
    numberLocale: 'en-US',
  },
  es: {
    appName: 'Agente RAG',
    language: {
      label: 'Idioma',
      switchTo: 'Cambiar a inglés',
    },
    sidebar: {
      openMenu: 'Abrir menú',
      showSidebar: 'Mostrar barra lateral',
      closeMenu: 'Cerrar menú',
      hideSidebar: 'Ocultar barra lateral',
      menuAria: 'Menú',
      sidebarAria: 'Barra lateral',
      newChat: 'Nueva conversación',
      history: 'Historial',
      noThreads: 'Todavía no hay conversaciones.',
      loadMore: 'Ver más',
    },
    chat: {
      greeting: 'Hola, ¿en qué te ayudo?',
      subtitle:
        'Adjuntá PDF o DOCX con el clip y preguntá sobre ellos o sobre la web. Si querés un informe en DOCX, pedíselo.',
      suggestionsAria: 'Sugerencias',
      suggestions: [
        'Resumí los archivos que adjunté',
        'Buscá en la web las novedades de LangGraph',
        '¿Qué temas cubren mis archivos?',
      ],
      disclaimer: 'El agente puede equivocarse. Verificá la información importante.',
      scrollToBottom: 'Ir al final',
      dismissWarning: 'Descartar aviso',
    },
    composer: {
      inputLabel: 'Escribí tu pregunta',
      placeholder: 'Preguntá lo que quieras',
      dropPlaceholder: 'Soltá los archivos para adjuntarlos',
      stop: 'Detener',
      send: 'Enviar',
      sendTitle: 'Enviar (Enter)',
    },
    attachments: {
      attachAria: 'Adjuntar PDF o DOCX',
      attachTitle: (maxFiles, maxMb) => `Adjuntar PDF o DOCX (hasta ${maxFiles} de ${maxMb} MB)`,
      listAria: 'Archivos adjuntos',
      all: 'Todos',
      allAria: 'Todos los archivos',
      allTitle: 'Buscar en todos los archivos',
      searchIn: (source) => `Buscar en ${source}`,
      excludeFile: 'No buscar en este archivo',
      includeFile: 'Buscar en este archivo',
      remove: 'Quitar',
      removeAria: (source) => `Quitar ${source}`,
      processing: 'Procesando…',
    },
    deleteDialog: {
      title: '¿Quitar este archivo?',
      bodyBefore: 'Se va a quitar ',
      bodyAfter: ' de esta conversación. No se puede deshacer.',
      confirm: 'Quitar',
      cancel: 'Cancelar',
    },
    mode: {
      legend: 'Modo de respuesta',
      fast: 'Rápido',
      fastHint: 'Respuesta directa',
      deep: 'Profundo',
      deepHint: 'Investiga a fondo con subagentes',
    },
    progress: {
      thinking: 'Pensando…',
      tools: {
        buscar_documentos: 'Buscando en tus documentos',
        buscar_web: 'Buscando en la web',
      },
      subagents: {
        investigador_docs: 'Investigador de documentos',
        investigador_web: 'Investigador web',
        redactor: 'Redactor',
      },
      todoStatus: {
        pending: 'pendiente',
        in_progress: 'en curso',
        completed: 'completada',
      },
    },
    message: {
      youPrefix: 'Vos: ',
      agentPrefix: 'Agente: ',
      scopePrefix: 'Alcance: ',
      incomplete: 'La respuesta quedó incompleta.',
      truncated: 'Respuesta truncada: se alcanzó el tope de consumo y puede estar incompleta.',
      unsourced:
        'Esta respuesta no cita tus documentos ni fuentes web: verificala antes de usarla.',
      downloadReport: 'Descargar informe (DOCX)',
      wordDocument: 'Documento de Word',
      copy: 'Copiar',
      copied: 'Copiado',
      copyAria: 'Copiar respuesta',
      copiedAria: 'Respuesta copiada',
      costLabel: (cost, tokens, searches) =>
        `Costo: US$ ${cost} · ${tokens} tokens · ${searches} búsquedas`,
    },
    citation: {
      eyebrow: 'Evidencia citada',
      page: (page) => `Página ${page}`,
      closeAria: 'Cerrar la evidencia',
      staleNotice:
        'Esta cita pertenece a una versión anterior o a un documento ya quitado del hilo.',
      prev: 'Anterior',
      prevAria: 'Cita anterior',
      next: 'Siguiente',
      nextAria: 'Cita siguiente',
    },
    context: {
      ariaLabel: 'Contexto del agente',
      tokensOf: (tokens, window) => `${tokens} de ${window} tokens de contexto`,
      summaryAt: (summaryAt) => `el historial se resume al llegar a ${summaryAt}`,
      summarized: 'ya se resumió el historial anterior (se conservan los últimos mensajes)',
    },
    numberLocale: 'es-AR',
  },
}
