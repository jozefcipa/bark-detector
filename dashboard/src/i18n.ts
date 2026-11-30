import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import LanguageDetector from 'i18next-browser-languagedetector'
import en from './locales/en.json'
import sk from './locales/sk.json'
import { setLocale } from './time'

export const languages = { en: 'English', sk: 'Slovenčina' } as const

const apply = (lng: string) => {
  document.documentElement.lang = lng
  setLocale(lng)
}

i18n.on('languageChanged', apply)

// ?lng=sk in the URL, else the user's choice (localStorage), else the browser language.
// Resources are bundled, so init runs synchronously before the first render.
i18n
  .use(LanguageDetector)
  .use(initReactI18next)
  .init({
    initAsync: false,
    resources: { en: { translation: en }, sk: { translation: sk } },
    supportedLngs: Object.keys(languages),
    load: 'languageOnly',
    fallbackLng: 'en',
    interpolation: { escapeValue: false },
    detection: { order: ['querystring', 'localStorage', 'navigator'], caches: ['localStorage'] },
  })

apply(i18n.resolvedLanguage ?? 'en')

export default i18n
