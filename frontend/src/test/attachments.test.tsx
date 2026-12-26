import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { DEFAULT_MAX_UPLOAD_BYTES, validateUploadFile } from '../lib/format'
import { isModelVisionCapable } from '../lib/models'
import { Composer } from '../components/chat/Composer'
import { FileAttachmentCard } from '../components/chat/FileAttachment'
import { uploadFileWithProgress } from '../api/upload'

vi.mock('../api/upload', () => ({
  uploadFileWithProgress: vi.fn(),
}))

describe('File validation, non-vision warning, and generated attachments', () => {
  it('accepts exact 25 MB boundary and rejects >25 MB and disallowed types', () => {
    expect(
      validateUploadFile({ name: 'exact.txt', size: DEFAULT_MAX_UPLOAD_BYTES, type: 'text/plain' }).valid,
    ).toBe(true)
    expect(
      validateUploadFile({ name: 'too-big.txt', size: DEFAULT_MAX_UPLOAD_BYTES + 1, type: 'text/plain' }).valid,
    ).toBe(false)
    expect(
      validateUploadFile({ name: 'malware.exe', size: 1024, type: 'application/x-msdownload' }).valid,
    ).toBe(false)
    expect(
      validateUploadFile({ name: 'page.html', size: 1024, type: 'text/html' }).valid,
    ).toBe(false)
    expect(
      validateUploadFile({ name: 'script.py', size: 512, type: 'text/x-python' }).valid,
    ).toBe(true)
  })

  it('detects vision capability accurately and shows warning when attaching image to non-vision model', async () => {
    expect(isModelVisionCapable('gpt-4o')).toBe(true)
    expect(isModelVisionCapable('llama3.2')).toBe(false)

    vi.mocked(uploadFileWithProgress).mockResolvedValue({
      id: 'f-1',
      user_id: 'u-1',
      conversation_id: 'c-1',
      message_id: null,
      bot_id: 'b-1',
      original_name: 'photo.png',
      mime_type: 'image/png',
      size_bytes: 1024,
      kind: 'image',
      source: 'upload',
      created_at: '2026-12-25T00:00:00Z',
    })

    render(
      <Composer
        conversationId="c-1"
        isStreaming={false}
        modelSupportsVision={false}
        activeModelId="llama3.2"
        onSend={vi.fn()}
        onStop={vi.fn()}
      />,
    )

    const input = screen.getByLabelText(/attach files/i) as HTMLInputElement
    const imageFile = new File(['pngdata'], 'photo.png', { type: 'image/png' })
    Object.defineProperty(input, 'files', {
      value: [imageFile],
      configurable: true,
    })
    fireEvent.change(input)

    expect(uploadFileWithProgress).toHaveBeenCalledTimes(1)
    await waitFor(() => {
      expect(screen.getByTestId('non-vision-warning')).toHaveTextContent(/does not appear to support vision/i)
    })
  })

  it('renders Generated badge for tool-generated files (source=tool, kind=generated)', () => {
    render(
      <FileAttachmentCard
        file={{
          id: 'gen-1',
          user_id: 'u-1',
          conversation_id: 'c-1',
          message_id: 'm-1',
          bot_id: 'b-1',
          original_name: 'report.csv',
          mime_type: 'text/csv',
          size_bytes: 2048,
          kind: 'generated',
          source: 'tool',
          created_at: '2026-12-25T00:00:00Z',
        }}
      />,
    )

    expect(screen.getByText('report.csv')).toBeInTheDocument()
    expect(screen.getByText('Generated')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /download report.csv/i })).toBeInTheDocument()
  })
})
