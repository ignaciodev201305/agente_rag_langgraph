import { expect, test } from '@playwright/test'

/** Arma un PDF mínimo con una línea de texto (offsets del xref calculados). */
function tinyPdf(text: string): Buffer {
  const stream = `BT /F1 12 Tf 72 720 Td (${text}) Tj ET`
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
    `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`,
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
  ]
  let pdf = '%PDF-1.4\n'
  const offsets: number[] = []
  objects.forEach((body, i) => {
    offsets.push(pdf.length)
    pdf += `${i + 1} 0 obj\n${body}\nendobj\n`
  })
  const xref = pdf.length
  pdf += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`
  pdf += offsets.map((o) => `${String(o).padStart(10, '0')} 00000 n \n`).join('')
  pdf += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`
  return Buffer.from(pdf, 'latin1')
}

test('los adjuntos pertenecen a su conversación', async ({ page }) => {
  await page.goto('/')
  const attached = page.getByRole('list', { name: 'Archivos adjuntos' })

  // Se adjunta antes del primer mensaje: la conversación recibe su id en el cliente.
  await page.getByLabel('Adjuntar PDF o DOCX').setInputFiles({
    name: 'notas.pdf',
    mimeType: 'application/pdf',
    buffer: tinyPdf('El cielo es azul'),
  })
  await expect(attached).toContainText('notas.pdf')
  // El diálogo de confirmación va en un portal: nada de forms anidados en el composer.
  await expect(page.locator('form form')).toHaveCount(0)

  await page.getByLabel('Escribí tu pregunta').fill('¿De qué color es el cielo?')
  await page.getByLabel('Escribí tu pregunta').press('Enter')
  const history = page.getByRole('navigation', { name: 'Historial' })
  await expect(history).toContainText('¿De qué color es el cielo?')

  // Una conversación nueva no hereda los adjuntos.
  await page.getByRole('button', { name: 'Nueva conversación' }).first().click()
  await expect(attached).toHaveCount(0)

  // Al volver a la conversación, su adjunto sigue ahí.
  await history.getByRole('button', { name: '¿De qué color es el cielo?' }).click()
  await expect(attached).toContainText('notas.pdf')
})
