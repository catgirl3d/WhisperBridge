"""
Help texts for WhisperBridge settings dialog.

Centralized dictionary of help texts for settings fields.
Each entry contains:
- 'tooltip': Short text shown on hover
- 'detailed': Rich HTML text shown on click of the "?" button, only for fields that have one
"""

HELP_TEXTS = {
    # API Tab
    "api.provider": {
        "tooltip": "Choose the AI provider for translations (OpenAI, Google, DeepL or a custom OpenAI-compatible API).",
        "detailed": "<b>AI Provider</b><br>Select the service to use for translations. Each provider has different models and pricing.<br><b>Custom:</b> any service with an OpenAI-compatible Chat Completions API, such as OpenRouter or a local server."
    },
    "api.base_url": {
        "tooltip": "Base URL of the OpenAI-compatible API, e.g. https://openrouter.ai/api/v1.",
        "detailed": "<b>Base URL</b><br>The address the requests are sent to. The app adds <b>/chat/completions</b> and <b>/models</b> to it. A full endpoint ending with <b>/chat/completions</b> is accepted too. The address must not contain a login, <b>?</b> or <b>#</b>. After you change the address, the <b>Test API</b> button loads its models."
    },
    "api.key": {
        "tooltip": "Enter your API key for the selected provider.",
        "detailed": "<b>API Key</b><br>Securely store your API key. It will be encrypted and used for authentication with the provider.<br><b>Custom:</b> use the key of your service. If a local server needs no key, enter any text."
    },
    "api.model": {
        "tooltip": "Select the AI model to use for translations.",
        "detailed": "<b>Model Selection</b><br>Choose the specific AI model. Newer models may provide better quality but cost more."
    },
    "api.timeout": {
        "tooltip": "Maximum time to wait for API responses (seconds).",
        "detailed": "<b>API Timeout</b><br>How long to wait for the provider to respond. Increase if you have slow internet."
    },
    "api.reasoning_effort_openai": {
        "tooltip": "Controls reasoning effort for OpenAI text translation only; it does not affect OCR/vision requests.",
        "detailed": "<b>Reasoning Effort</b><br>Applies only to OpenAI text translation requests. It is not sent for OCR/vision requests.<br><b>No override (model default):</b> do not send the reasoning_effort parameter.<br><b>none:</b> do not reason, the fastest. Some models, such as GPT-6 Astra, refuse it: choose <b>low</b> for them.<br><b>low/medium/high/xhigh:</b> reason more, answer later."
    },
    "api.reasoning_effort_google": {
        "tooltip": "How long Gemini thinks before it translates; it does not affect OCR/vision requests.",
        "detailed": "<b>Reasoning Effort</b><br>Applies to translations and styles with Gemini 3 and newer. Gemini 2.5 does not know it and ignores it.<br><b>No override (model default):</b> the model decides. Gemini 4 thinks long then.<br><b>minimal:</b> almost no thinking. A translation is hardly faster than with <b>low</b>. Some models, such as Gemini 4 Neon and Gemini 3.8 Flash, refuse it: choose <b>low</b> for them.<br><b>low:</b> fast, good for most translations.<br><b>medium/high:</b> think more, answer later."
    },
    "api.vision_model_openai": {
        "tooltip": "Model for OpenAI vision tasks (OCR with images).",
        "detailed": "<b>OpenAI Vision Model</b><br>Used for OCR when processing screenshots. Requires vision-capable model like gpt-6-luna."
    },
    "api.vision_model_google": {
        "tooltip": "Model for Google vision tasks (OCR with images).",
        "detailed": "<b>Google Vision Model</b><br>Used for OCR when processing screenshots. Requires vision-capable model like gemini-3.6-flash."
    },
    "api.vision_model_custom": {
        "tooltip": "Optional model for OCR with images on your custom provider.",
        "detailed": "<b>Custom Vision Model</b><br>Used for OCR when processing screenshots. Leave it empty if your endpoint has no model that can read images: translation and styles still work."
    },
    "api.deepl_plan": {
        "tooltip": "Select your DeepL subscription plan (free or pro).",
        "detailed": "<b>DeepL Plan</b><br>Free plan has limits, Pro plan offers unlimited translations and better quality."
    },

    # Translation Tab
    "translation.auto_swap": {
        "tooltip": "Russian and Ukrainian are translated to English, everything else to Russian.",
    },
    "translation.system_prompt": {
        "tooltip": "Custom instructions for the translation model.",
        "detailed": "<b>System Prompt</b><br>Instructions that guide how the AI translates."
    },

    "ocr.llm_prompt": {
        "tooltip": "Instructions for LLM-based OCR processing.",
        "detailed": "<b>LLM OCR Prompt</b><br>Tell the AI how to extract and format text from images."
    },

    # Hotkeys Tab
    "hotkeys.show_translator": {
        "tooltip": "Hotkey to show the overlay translator window.",
        "detailed": "<b>Show Translator</b><br>Global hotkey to open the overlay translation interface. Format: ctrl+shift+t or alt+f1"
    },
    "hotkeys.capture_screen": {
        "tooltip": "Hotkey to capture screen region for OCR translation.",
        "detailed": "<b>Capture Screen</b><br>Select area of screen for OCR processing. Requires OCR to be enabled."
    },
    "hotkeys.copy_translate": {
        "tooltip": "Hotkey to copy clipboard text and translate it.",
        "detailed": "<b>Copy→Translate</b><br>Copies text from clipboard and opens translator. Useful for text that can't be selected."
    },
    "hotkeys.auto_copy_hotkey": {
        "tooltip": "Automatically copy translated text\nto clipboard when using hotkeys.",
    },

    # General Tab
    "general.log_level": {
        "tooltip": "Set logging verbosity for debugging and troubleshooting.",
        "detailed": "<b>Log Level</b><br><b>DEBUG:</b> Most verbose, for development<br><b>INFO:</b> Normal operation<br><b>WARNING/ERROR:</b> Only issues"
    },
}
