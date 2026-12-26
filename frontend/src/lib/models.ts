import type { LLMProvider, ModelInfo, ProviderType } from '../types/api'

const VISION_PATTERNS: RegExp[] = [
  /gpt-4o/i,
  /gpt-4\.1/i,
  /gpt-4-turbo/i,
  /gpt-4-vision/i,
  /\bo1\b/i,
  /\bo3\b/i,
  /\bo4-mini/i,
  /claude-3/i,
  /claude-4/i,
  /claude-sonnet-4/i,
  /claude-opus-4/i,
  /claude-haiku-4/i,
  /grok-2-vision/i,
  /grok-3/i,
  /grok-4/i,
  /grok-vision/i,
  /gemini/i,
  /llava/i,
  /bakllava/i,
  /qwen.*vl/i,
  /llama.*vision/i,
  /pixtral/i,
  /minicpm-v/i,
  /vision/i,
  /gemma3/i,
]

export function isModelVisionCapable(
  modelId: string | null | undefined,
  provider?: Pick<LLMProvider, 'extra_config' | 'type'> | null,
  modelInfo?: ModelInfo | null,
): boolean | null {
  if (!modelId) return null
  if (typeof modelInfo?.supports_vision === 'boolean') return modelInfo.supports_vision
  const override = provider?.extra_config?.supports_vision
  if (typeof override === 'boolean') return override
  const modelOverrides = provider?.extra_config?.vision_models
  if (Array.isArray(modelOverrides) && modelOverrides.includes(modelId)) return true
  return VISION_PATTERNS.some((re) => re.test(modelId))
}

export const PROVIDER_META: Record<
  ProviderType,
  { label: string; defaultBaseUrl: string; requiresBaseUrl: boolean; requiresApiKey: boolean }
> = {
  openai: {
    label: 'OpenAI',
    defaultBaseUrl: 'https://api.openai.com/v1',
    requiresBaseUrl: false,
    requiresApiKey: true,
  },
  anthropic: {
    label: 'Anthropic',
    defaultBaseUrl: 'https://api.anthropic.com',
    requiresBaseUrl: false,
    requiresApiKey: true,
  },
  xai: {
    label: 'xAI (Grok)',
    defaultBaseUrl: 'https://api.x.ai/v1',
    requiresBaseUrl: false,
    requiresApiKey: true,
  },
  ollama: {
    label: 'Ollama (Local)',
    defaultBaseUrl: 'http://host.docker.internal:11434',
    requiresBaseUrl: true,
    requiresApiKey: false,
  },
  'openai-compatible': {
    label: 'OpenAI-compatible',
    defaultBaseUrl: 'http://host.docker.internal:8000/v1',
    requiresBaseUrl: true,
    requiresApiKey: false,
  },
}
