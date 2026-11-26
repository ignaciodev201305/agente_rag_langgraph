// Validación en el cliente de los adjuntos: el servidor manda, esto solo ahorra subidas inútiles.

export const ALLOWED_EXTENSIONS = ['.pdf', '.docx']
export const MAX_FILES = 10
export const MAX_MB = 20

/** Devuelve el motivo por el que un archivo no se sube, o null si está bien. */
export function validateFile(file: Pick<File, 'name' | 'size'>): string | null {
  const name = file.name.toLowerCase()
  if (!ALLOWED_EXTENSIONS.some((ext) => name.endsWith(ext))) {
    return `${file.name}: solo se aceptan archivos .pdf y .docx.`
  }
  if (file.size === 0) return `${file.name}: el archivo está vacío.`
  if (file.size > MAX_MB * 1024 * 1024) return `${file.name}: supera los ${MAX_MB} MB.`
  return null
}

/** Motivos por los que no se puede subir el lote; vacío si está todo bien. */
export function validateFiles(files: Pick<File, 'name' | 'size'>[]): string[] {
  if (files.length > MAX_FILES) return [`Máximo ${MAX_FILES} archivos por vez.`]
  return files.map(validateFile).filter((p): p is string => p !== null)
}
