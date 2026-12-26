import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MarkdownRenderer } from '../components/chat/MarkdownRenderer'

describe('MarkdownRenderer', () => {
  it('renders headings, lists, GFM tables, inline code, and strips raw HTML', () => {
    const md = [
      '# Heading One',
      '',
      '- item alpha',
      '- item beta',
      '',
      '| Name | Value |',
      '| --- | --- |',
      '| foo | 42 |',
      '',
      'Use `inline_code()` safely.',
      '',
      '<script>alert("xss")</script>',
    ].join('\n')

    const { container } = render(<MarkdownRenderer content={md} />)
    expect(screen.getByRole('heading', { level: 1, name: 'Heading One' })).toBeInTheDocument()
    expect(screen.getByText('item alpha')).toBeInTheDocument()
    expect(screen.getByRole('table')).toBeInTheDocument()
    expect(screen.getByText('42')).toBeInTheDocument()
    expect(screen.getByText('inline_code()')).toBeInTheDocument()
    expect(container.querySelector('script')).toBeNull()
  })

  it('copies fenced code block content on Copy button click', async () => {
    const md = '```ts\nconst x = 1 + 2\n```'
    const user = userEvent.setup()
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined)

    render(<MarkdownRenderer content={md} />)
    expect(screen.getByText('ts')).toBeInTheDocument()

    const copyBtn = screen.getByRole('button', { name: /copy code/i })
    await user.click(copyBtn)

    expect(writeText).toHaveBeenCalledWith('const x = 1 + 2')
    expect(await screen.findByText('Copied')).toBeInTheDocument()
  })
})
