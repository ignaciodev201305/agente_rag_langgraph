import { expect, test } from '@playwright/test'

test('flujo feliz: pregunta en modo rápido, respuesta y costo', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Agente RAG' })).toBeVisible()

  await page.getByLabel('Escribí tu pregunta').fill('¿Hola, quién sos?')
  await page.getByLabel('Escribí tu pregunta').press('Enter')

  // Los tokens de la respuesta fake llegan por SSE y el markdown se renderiza saneado.
  const answer = page.getByRole('listitem').filter({ hasText: 'Agente:' })
  await expect(answer).toContainText('Hola, esta es una respuesta de prueba.')
  await expect(answer.locator('strong')).toHaveText('respuesta')

  // Costo y tokens del evento done.
  await expect(answer.getByText(/Costo: US\$ .* tokens/)).toBeVisible()

  // El indicador de contexto aparece después de la respuesta.
  await expect(page.getByRole('progressbar', { name: 'Contexto del agente' })).toBeVisible()

  // La conversación aparece en el historial.
  await expect(page.getByRole('navigation', { name: 'Historial' })).toContainText('¿Hola, quién sos?')
})
