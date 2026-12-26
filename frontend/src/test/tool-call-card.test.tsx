import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ToolCallCard } from '../components/chat/ToolCallCard'

describe('ToolCallCard', () => {
  it('renders collapsed by default for done calls and expands to show args and output', async () => {
    const user = userEvent.setup()
    render(
      <ToolCallCard
        toolCall={{
          id: 'tc-1',
          name: 'web_search',
          arguments: { query: 'AnyBot architecture' },
          status: 'done',
          output: 'Found 3 results',
          duration_ms: 240,
          truncated: true,
        }}
      />,
    )

    expect(screen.getByText('web_search')).toBeInTheDocument()
    expect(screen.getByText('Done')).toBeInTheDocument()
    expect(screen.getByText('240 ms')).toBeInTheDocument()
    expect(screen.queryByText(/AnyBot architecture/)).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /web_search/i }))
    expect(screen.getByText(/AnyBot architecture/)).toBeInTheDocument()
    expect(screen.getByText(/Found 3 results/)).toBeInTheDocument()
    expect(screen.getByText('Truncated')).toBeInTheDocument()
  })

  it('renders running and error states clearly', () => {
    const { rerender } = render(
      <ToolCallCard
        toolCall={{
          id: 'tc-2',
          name: 'shell_exec',
          arguments: { command: 'ls -la' },
          status: 'running',
        }}
      />,
    )
    expect(screen.getByText('Running')).toBeInTheDocument()

    rerender(
      <ToolCallCard
        key="error"
        defaultExpanded
        toolCall={{
          id: 'tc-2',
          name: 'shell_exec',
          arguments: { command: 'bad-cmd' },
          status: 'error',
          error: 'Command not found',
        }}
      />,
    )
    expect(screen.getByText('Error', { selector: 'span' })).toBeInTheDocument()
    expect(screen.getByText('Command not found')).toBeInTheDocument()
  })
})
