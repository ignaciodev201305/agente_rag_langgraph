import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { DICT, type Locale, type Messages } from '@/i18n/dict'

const STORAGE_KEY = 'rag-agent-locale'

interface I18nContextValue {
  locale: Locale
  setLocale: (locale: Locale) => void
  toggleLocale: () => void
  t: Messages
}

// Default fallback uses 'es' so isolated component tests without a provider remain backwards-compatible.
const I18nContext = createContext<I18nContextValue>({
  locale: 'es',
  setLocale: () => {},
  toggleLocale: () => {},
  t: DICT.es,
})

function readInitialLocale(defaultLocale: Locale): Locale {
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY)
    if (stored === 'en' || stored === 'es') return stored
  } catch {
    // Ignore storage access errors in restricted environments.
  }
  return defaultLocale
}

export function I18nProvider({
  children,
  defaultLocale = 'en',
}: {
  children: ReactNode
  defaultLocale?: Locale
}) {
  const [locale, setLocaleState] = useState<Locale>(() => readInitialLocale(defaultLocale))

  const setLocale = useCallback((next: Locale) => {
    setLocaleState(next)
    try {
      window.localStorage.setItem(STORAGE_KEY, next)
    } catch {
      // Ignore storage write errors.
    }
  }, [])

  const toggleLocale = useCallback(() => {
    setLocale(locale === 'en' ? 'es' : 'en')
  }, [locale, setLocale])

  const t = DICT[locale]

  useEffect(() => {
    document.documentElement.lang = locale
    document.title = t.appName
  }, [locale, t.appName])

  return (
    <I18nContext.Provider value={{ locale, setLocale, toggleLocale, t }}>
      {children}
    </I18nContext.Provider>
  )
}

export function useI18n(): I18nContextValue {
  return useContext(I18nContext)
}
