# توثيق الأساس الموحد لبوابة مدد AI (Foundation Inventory)

> **آخر تحديث وتوليد آلي:** `2026-12-07 05:04:10 UTC`  
> **مصدر الحقيقة:** `app/core/providers.py` + `app/core/data/ssot_catalog.json` + `data/mdd_gateway.db`  
> **نطاق الوثيقة:** توثيق المزودين والحسابات والنماذج والحدود والأدلة فقط (بدون منطق التوجيه).

---

## 1. المزودون المعرّفون (`providers.py`)

| ID | Slug | الاسم | نطاق الحصة (`quota_scope`) | التوقيت المرجعي للتصفير | التصفير المتبقي الآن | فحص `/auth/key` |
| :---: | :--- | :--- | :--- | :--- | :---: | :---: |
| `24` | `google_gemini` | Google Gemini | `per_model` | `America/Los_Angeles` | `02:55` | لا |
| `1` | `groq` | Groq Cloud | `per_model` | `UTC` | `18:55` | لا |
| `20` | `openrouter` | OpenRouter | `per_channel` | `UTC` | `18:55` | نعم (مجاني) |
| `25` | `cerebras` | Cerebras Inference | `per_model` | `UTC` | `18:55` | لا |
| `26` | `nvidia_nim` | NVIDIA NIM | `per_model` | `UTC` | `18:55` | لا |
| `27` | `mistral` | Mistral AI | `per_model` | `UTC` | `18:55` | لا |
| `99` | `custom` | Custom / Local | `per_channel` | `UTC` | `18:55` | لا |

---

## 2. الحسابات والقنوات المربوطة (`channels`)

| ID | الاسم | المالك (`owner_label`) | المزود | بصمة المفتاح | الخطة | مجموعة الحساب (`account_group`) | النطاق | الانتهاء | الحالة |
| :---: | :--- | :--- | :--- | :---: | :---: | :--- | :--- | :---: | :---: |
| `2` | [Groq #01] royale.husam3@gmail.com | royale.husam3@gmail.com | Groq Cloud | `6daa699b` | `free` | `groq_ch2_6daa699b` | `per_model` | `—` | Active |
| `1` | [OpenRouter #01] royale.husam3@gmail.com | royale.husam3@gmail.com | OpenRouter | `9ad02d13` | `free` | `db98cdcf-79d5-5794-9377-a6f25f167d9b` | `per_channel` | `—` | Active |
| `15` | [OpenRouter #02] omer1 | omer1 | OpenRouter | `4f6f217b` | `free` | `e667269b-a583-596d-8e39-6f445730026d` | `per_channel` | `2027-05-29` | Active |
| `16` | [OpenRouter #03] omer2 | omer2 | OpenRouter | `554dda33` | `free` | `37f5b1a8-ef30-5563-a1c6-754f67838e20` | `per_channel` | `2027-05-29` | Active |
| `17` | [OpenRouter #04] omer3 | omer3 | OpenRouter | `b783f74e` | `free` | `d789f3ed-6484-518a-95bc-859f8d29678e` | `per_channel` | `2027-05-29` | Active |
| `18` | [OpenRouter #05] omer4 | omer4 | OpenRouter | `563e6cf6` | `free` | `260c10c1-63ad-5bf4-8aca-0c9841843448` | `per_channel` | `2027-05-29` | Active |
| `3` | [Gemini #01] alihamoed22@gmail.com | alihamoed22@gmail.com | Google Gemini | `43916b4c` | `free` | `google_gemini_ch3_43916b4c` | `per_model` | `—` | Active |
| `4` | [Gemini #02] mttr3y@gmail.com | mttr3y@gmail.com | Google Gemini | `e9161979` | `free` | `google_gemini_ch4_e9161979` | `per_model` | `—` | Active |
| `5` | [Gemini #03] royale.husam@gmail.com | royale.husam@gmail.com | Google Gemini | `da14a316` | `free` | `google_gemini_ch5_da14a316` | `per_model` | `—` | Active |
| `9` | [Gemini #04] omer1 | omer1 | Google Gemini | `1a345134` | `free` | `google_gemini_ch9_1a345134` | `per_model` | `—` | Active |
| `10` | [Gemini #05] omer2 | omer2 | Google Gemini | `bdb5ab06` | `free` | `google_gemini_ch10_bdb5ab06` | `per_model` | `—` | Active |
| `11` | [Gemini #06] omer3 | omer3 | Google Gemini | `7a33ab78` | `free` | `google_gemini_ch11_7a33ab78` | `per_model` | `—` | Active |
| `12` | [Gemini #07] omer4 | omer4 | Google Gemini | `8f665dad` | `free` | `google_gemini_ch12_8f665dad` | `per_model` | `—` | Active |
| `13` | [Gemini #08] sam1 | sam1 | Google Gemini | `f5fc08b5` | `free` | `google_gemini_ch13_f5fc08b5` | `per_model` | `—` | Active |
| `14` | [Gemini #09] sam2 | sam2 | Google Gemini | `b117f9ed` | `free` | `google_gemini_ch14_b117f9ed` | `per_model` | `—` | Active |

---

## 3. كتالوج النماذج والمواصفات التقنية (`models_catalog`)

| النموذج | المزود | العائلة | النوع (`endpoint_kind`) | السياق | أقصى إخراج | أدوات | رؤية | تفكير | JSON | مفتوح الأوزان | القيود والملاحظات (`provider_constraints`) | الحالة |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :---: |
| `whisper-large-v3` | Groq Cloud | `whisper` | `audio_stt` | 448 | 448 | — | — | — | — | ✅ | — | `active` |
| `whisper-large-v3-turbo` | Groq Cloud | `whisper` | `audio_stt` | 448 | 448 | — | — | — | — | ✅ | — | `active` |
| `canopylabs/orpheus-arabic-saudi` | Groq Cloud | `canopylabs` | `audio_tts` | 4,000 | 50,000 | — | — | — | — | — | — | `active` |
| `canopylabs/orpheus-v1-english` | Groq Cloud | `canopylabs` | `audio_tts` | 4,000 | 50,000 | — | — | — | — | — | — | `active` |
| `allam-2-7b` | Groq Cloud | `allam` | `chat` | 4,096 | 4,096 | — | — | — | ✅ | ✅ | Context 4096 only; fastest Arabic & JSON (99-129ms); 7000 RPD / 6000 TPM / 500k TPD | `active` |
| `openai/gpt-oss-120b` | Groq Cloud | `openai` | `chat` | 131,072 | 65,536 | ✅ | — | ✅ | ✅ | ✅ | TPM=8000, TPD=200k; verified tools; thinking consumed tokens in short json_mode test (400 at 48 tok) | `active` |
| `openai/gpt-oss-20b` | Groq Cloud | `openai` | `chat` | 131,072 | 65,536 | ✅ | — | ✅ | ✅ | ✅ | TPM=8000, TPD=200k; verified basic + tools + json_mode | `active` |
| `qwen/qwen3.8-27b` | Groq Cloud | `qwen` | `chat` | 131,072 | 16,384 | — | ✅ | ✅ | ✅ | ✅ | ITPM=7000, OTPM=1000 (max_output_cap=950); failed tool_use_failed in live tools test | `active` |
| `meta-llama/llama-prompt-guard-2-22m` | Groq Cloud | `meta-llama` | `moderation` | 512 | 512 | — | — | — | — | ✅ | Moderation prompt-guard; 14400 RPD / 15000 TPM (live header) | `active` |
| `meta-llama/llama-prompt-guard-2-86m` | Groq Cloud | `meta-llama` | `moderation` | 512 | 512 | — | — | — | — | ✅ | Moderation prompt-guard; 14400 RPD / 15000 TPM (live header) | `active` |
| `openai/gpt-oss-safeguard-20b` | Groq Cloud | `openai` | `moderation` | 131,072 | 65,536 | — | — | ✅ | ✅ | ✅ | Moderation safeguard; 1000 RPD / 2000 TPM (live header) | `active` |
| `google/lyria-3-clip-preview` | OpenRouter | `lyria` | `audio_music` | 1,048,576 | 65,536 | — | ✅ | — | ✅ | — | Music model | `active` |
| `google/lyria-3-pro-preview` | OpenRouter | `lyria` | `audio_music` | 1,048,576 | 65,536 | — | ✅ | — | ✅ | — | Music model | `active` |
| `baidu/ernie-5.5-flash-preview:free` | OpenRouter | `baidu` | `chat` | 1,024,000 | 921,600 | ✅ | — | ✅ | ✅ | — | — | `deprecated` |
| `google/gemma-4-26b-a4b-it:free` | OpenRouter | `google` | `chat` | 262,144 | 32,768 | ✅ | ✅ | ✅ | ✅ | ✅ | Frequent upstream_provider_shared_pool 429 (3/3 in test) | `active` |
| `google/gemma-4-31b-it:free` | OpenRouter | `google` | `chat` | 262,144 | 32,768 | ✅ | ✅ | ✅ | ✅ | ✅ | Frequent upstream_provider_shared_pool 429 (3/3 in test) | `active` |
| `inclusionai/ling-3.2-flash:free` | OpenRouter | `ling` | `chat` | 131,072 | 8,192 | ✅ | — | — | ✅ | — | Historical model in logs; removed from OpenRouter free tier | `deprecated` |
| `liquid/lfm-3-1.7b:free` | OpenRouter | `liquid` | `chat` | 262,144 | 8,192 | ✅ | — | ✅ | ✅ | ✅ | Frequent upstream_provider_shared_pool 429 (2/3 in test) | `active` |
| `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | OpenRouter | `nvidia` | `chat` | 256,000 | 65,536 | ✅ | ✅ | ✅ | — | ✅ | — | `active` |
| `nvidia/nemotron-3-ultra-550b-a55b:free` | OpenRouter | `nvidia` | `chat` | 1,000,000 | 65,536 | ✅ | — | ✅ | — | ✅ | — | `active` |
| `nvidia/nemotron-3.5-lightning:free` | OpenRouter | `nvidia` | `chat` | 1,000,000 | 65,536 | ✅ | — | ✅ | — | ✅ | — | `active` |
| `nvidia/nemotron-3.5-super-vl:free` | OpenRouter | `nvidia` | `chat` | 1,000,000 | 131,072 | ✅ | ✅ | ✅ | ✅ | ✅ | Verified fast basic+tools+JSON + vision | `active` |
| `openrouter/free` | OpenRouter | `openrouter` | `chat` | 200,000 | 0 | ✅ | ✅ | ✅ | ✅ | — | Dynamic free auto-router across active free models | `active` |
| `particle-ai/particle-1:free` | OpenRouter | `particle-ai` | `chat` | 1,048,576 | 943,718 | ✅ | ✅ | ✅ | ✅ | — | Slow (8.7-18.6s) + occasional upstream_provider_shared_pool 429 | `active` |
| `recursive/flint-v1.1:free` | OpenRouter | `recursive` | `chat` | 262,144 | 235,929 | ✅ | — | ✅ | ✅ | — | Verified basic+tools+JSON | `active` |
| `scaledown/toolcall:free` | OpenRouter | `scaledown` | `chat` | 1,000,000 | 900,000 | ✅ | — | — | — | — | Requires non-empty 'tools' array (400 without tools; 200 with tools) | `restricted` |
| `stealth/tinsel-alpha` | OpenRouter | `stealth` | `chat` | 1,048,576 | 943,718 | ✅ | ✅ | ✅ | ✅ | — | Verified basic+tools+JSON; reasoning consumes max_tokens at <=128 | `active` |
| `~recursive/flint-latest:free` | OpenRouter | `flint` | `chat` | 262,144 | 235,929 | ✅ | — | ✅ | ✅ | — | Alias of recursive/flint-v1.1:free | `active` |
| `lyria-3-clip-preview` | Google Gemini | `gemini` | `audio_music` | 1,048,576 | 65,536 | — | — | — | — | — | — | `active` |
| `lyria-3-pro-preview` | Google Gemini | `gemini` | `audio_music` | 1,048,576 | 65,536 | — | — | — | — | — | — | `active` |
| `lyria-3.5` | Google Gemini | `gemini` | `audio_music` | 1,048,576 | 65,536 | — | — | — | — | — | — | `active` |
| `lyria-realtime-exp` | Google Gemini | `gemini` | `audio_music` | 1,048,576 | 65,536 | — | — | — | — | — | — | `active` |
| `gemini-3.5-transcribe` | Google Gemini | `gemini` | `audio_stt` | 98,304 | 32,768 | — | — | — | — | — | — | `active` |
| `gemini-2.5-flash-preview-tts` | Google Gemini | `gemini` | `audio_tts` | 8,192 | 16,384 | — | — | — | — | — | — | `active` |
| `gemini-2.5-pro-preview-tts` | Google Gemini | `gemini` | `audio_tts` | 8,192 | 16,384 | — | — | — | — | — | — | `active` |
| `gemini-3.1-flash-tts-preview` | Google Gemini | `gemini` | `audio_tts` | 8,192 | 16,384 | — | — | — | — | — | — | `active` |
| `gemini-3.8-flash-lite-tts` | Google Gemini | `gemini` | `audio_tts` | 8,192 | 16,384 | — | — | — | — | — | — | `active` |
| `gemini-3.8-flash-tts` | Google Gemini | `gemini` | `audio_tts` | 8,192 | 16,384 | — | — | — | — | — | TTS audio/wav output only (400 on OpenAI chat/completions) | `active` |
| `gemini-1.5-flash` | Google Gemini | `gemini-1.5` | `chat` | 1,000,000 | 8,192 | ✅ | ✅ | — | ✅ | — | Historical model in logs; retired | `deprecated` |
| `gemini-2.5-flash` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | — | `deprecated` |
| `gemini-2.5-flash-lite` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | — | `deprecated` |
| `gemini-2.5-pro` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | — | `deprecated` |
| `gemini-3-flash-preview` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | Verified tools+JSON; thinking consumes max_tokens (use >=256 for JSON) | `active` |
| `gemini-3.1-flash-lite` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | — | `active` |
| `gemini-3.1-flash-lite-preview` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | — | `active` |
| `gemini-3.1-pro-preview` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | — | `restricted` |
| `gemini-3.1-pro-preview-customtools` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | — | `restricted` |
| `gemini-3.5-flash` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | 20 RPD free tier; thinking consumes max_tokens (use >=256 for JSON) | `active` |
| `gemini-3.5-flash-lite` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | — | `active` |
| `gemini-3.6-flash` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | Verified tools+JSON; thinking consumes max_tokens (use >=256 for JSON) | `active` |
| `gemini-3.7-flash` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | OpenAI-compat hangs on 503 overload (fast 503 on native :generateContent); probe unverified | `active` |
| `gemini-3.8-flash` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | 20 RPD free tier; OpenAI-compat hangs on 503 overload (fast 503 on native :generateContent) | `active` |
| `gemini-4-argon` | Google Gemini | `gemini` | `chat` | 1,048,576 | 32,768 | ✅ | ✅ | ✅ | ✅ | — | — | `deprecated` |
| `gemini-4-carbon` | Google Gemini | `gemini` | `chat` | 1,048,576 | 32,768 | ✅ | ✅ | ✅ | ✅ | — | — | `restricted` |
| `gemini-4-hydrogen` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | Verified tools+JSON; thinking consumes max_tokens (use >=256 for JSON) | `active` |
| `gemini-4-neon` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | — | `restricted` |
| `gemini-flash-latest` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | — | `active` |
| `gemini-flash-lite-latest` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | — | `active` |
| `gemini-omni-1.1-flash` | Google Gemini | `gemini` | `chat` | 131,072 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | — | `restricted` |
| `gemini-omni-1.2-flash` | Google Gemini | `gemini` | `chat` | 131,072 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | — | `restricted` |
| `gemini-omni-flash-preview` | Google Gemini | `gemini` | `chat` | 131,072 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | — | `restricted` |
| `gemini-pro-latest` | Google Gemini | `gemini` | `chat` | 1,048,576 | 65,536 | ✅ | ✅ | ✅ | ✅ | — | — | `restricted` |
| `gemma-4-26b-a4b-it` | Google Gemini | `gemma-4` | `chat` | 262,144 | 32,768 | ✅ | ✅ | ✅ | ✅ | ✅ | Open weights MoE; verified JSON, susceptible to 503 high demand spikes | `active` |
| `gemma-4-31b-it` | Google Gemini | `gemma-4` | `chat` | 262,144 | 32,768 | ✅ | ✅ | ✅ | ✅ | ✅ | Open weights; susceptible to 503 high demand spikes | `active` |
| `gemini-2.5-computer-use-preview-10-2025` | Google Gemini | `gemini` | `computer_use` | 131,072 | 65,536 | — | ✅ | ✅ | — | — | — | `restricted` |
| `gemini-decision-1` | Google Gemini | `gemini` | `decision` | 262,144 | 1 | — | — | — | — | — | — | `restricted` |
| `deep-research-max-preview-04-2026` | Google Gemini | `gemini` | `deep_research` | 1,048,576 | 65,536 | — | — | ✅ | — | — | — | `restricted` |
| `deep-research-preview-04-2026` | Google Gemini | `gemini` | `deep_research` | 1,048,576 | 65,536 | — | — | ✅ | — | — | — | `restricted` |
| `gemini-embedding-001` | Google Gemini | `gemini-embedding` | `embedding` | 2,048 | 1 | — | — | — | — | — | — | `active` |
| `gemini-embedding-2` | Google Gemini | `gemini-embedding` | `embedding` | 8,192 | 1 | — | — | — | — | — | — | `active` |
| `gemini-embedding-2-preview` | Google Gemini | `gemini-embedding` | `embedding` | 8,192 | 1 | — | — | — | — | — | — | `active` |
| `gemini-2.5-flash-image` | Google Gemini | `gemini` | `image` | 32,768 | 32,768 | — | ✅ | — | — | — | — | `active` |
| `gemini-3-pro-image` | Google Gemini | `gemini` | `image` | 131,072 | 32,768 | — | ✅ | ✅ | — | — | — | `active` |
| `gemini-3-pro-image-preview` | Google Gemini | `gemini` | `image` | 131,072 | 32,768 | — | ✅ | ✅ | — | — | — | `active` |
| `gemini-3.1-flash-image` | Google Gemini | `gemini` | `image` | 65,536 | 65,536 | — | ✅ | ✅ | — | — | — | `restricted` |
| `gemini-3.1-flash-image-preview` | Google Gemini | `gemini` | `image` | 65,536 | 65,536 | — | ✅ | ✅ | — | — | — | `active` |
| `gemini-3.1-flash-lite-image` | Google Gemini | `gemini` | `image` | 65,536 | 65,536 | — | ✅ | ✅ | — | — | — | `active` |
| `gemini-nano-banana-2.1` | Google Gemini | `gemini` | `image` | 65,536 | 65,536 | — | ✅ | ✅ | — | — | — | `active` |
| `nano-banana-pro-preview` | Google Gemini | `gemini` | `image` | 131,072 | 32,768 | — | ✅ | ✅ | — | — | — | `active` |
| `antigravity-preview-05-2026` | Google Gemini | `gemini` | `interactions_api` | 1,048,576 | 65,536 | — | — | — | — | — | Only supports Interactions API (400 on chat/completions) | `restricted` |
| `antigravity-preview-09-2026` | Google Gemini | `gemini` | `interactions_api` | 1,048,576 | 65,536 | — | — | — | — | — | Only supports Interactions API (400 on chat/completions) | `restricted` |
| `antigravity-preview-latest` | Google Gemini | `gemini` | `interactions_api` | 1,048,576 | 65,536 | — | — | — | — | — | Only supports Interactions API (400 on chat/completions) | `restricted` |
| `gemini-2.5-flash-native-audio-latest` | Google Gemini | `gemini` | `live_bidi` | 131,072 | 8,192 | — | — | ✅ | — | — | — | `active` |
| `gemini-2.5-flash-native-audio-preview-09-2025` | Google Gemini | `gemini` | `live_bidi` | 131,072 | 8,192 | — | — | ✅ | — | — | — | `active` |
| `gemini-2.5-flash-native-audio-preview-12-2025` | Google Gemini | `gemini` | `live_bidi` | 131,072 | 8,192 | — | — | ✅ | — | — | — | `active` |
| `gemini-3.1-flash-live-preview` | Google Gemini | `gemini` | `live_bidi` | 131,072 | 65,536 | — | — | — | — | — | — | `active` |
| `gemini-3.5-live-translate-preview` | Google Gemini | `gemini` | `live_bidi` | 16,384 | 32,768 | — | — | — | — | — | — | `active` |
| `gemini-3.5-transcribe-live` | Google Gemini | `gemini` | `live_bidi` | 131,072 | 65,536 | — | — | — | — | — | — | `active` |
| `gemini-3.8-live` | Google Gemini | `gemini` | `live_bidi` | 131,072 | 65,536 | — | — | — | — | — | — | `active` |
| `gemini-3.8-live-extended-thinking` | Google Gemini | `gemini` | `live_bidi` | 131,072 | 65,536 | — | — | ✅ | — | — | — | `active` |
| `gemini-4-live` | Google Gemini | `gemini` | `live_bidi` | 131,072 | 65,536 | — | — | ✅ | — | — | — | `active` |
| `gemini-4-live-translate` | Google Gemini | `gemini` | `live_bidi` | 16,384 | 32,768 | — | — | — | — | — | — | `active` |
| `gemini-robotics-er-2-streaming-preview` | Google Gemini | `gemini` | `live_bidi` | 131,072 | 65,536 | — | — | — | — | — | — | `active` |
| `aqa` | Google Gemini | `gemini` | `qa_grounding` | 7,168 | 1,024 | — | — | — | — | — | — | `restricted` |
| `gemini-robotics-er-2-preview` | Google Gemini | `gemini` | `robotics` | 131,072 | 65,536 | — | ✅ | ✅ | — | — | — | `active` |
| `genie-4` | Google Gemini | `gemini` | `world_gen` | 1,048,576 | 65,536 | — | — | — | — | — | — | `restricted` |

---

## 4. مصفوفة الحدود والإتاحة بالأدلة (`channel_model_limits`)

### أ. ملخص الحدود الموثّقة حسب `(المزود × النموذج)`

| المزود | النموذج / النطاق | الإتاحة (`entitlement`) | `RPM` | `RPD` | `TPM` | `ITPM` | `OTPM` | `TPD` | `Max Out Cap` | المصدر (`source`) | الدليل (`evidence_note`) |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :--- |
| Groq Cloud (1 قنوات) | `allam-2-7b` | `verified` | 30 | 7,000 | 6,000 | — | — | 500,000 | 4,096 | `live_header` | Groq live headers: 7000 RPD, 6000 TPM; Groq docs: 30 RPM, 500k TPD; /models ctx=4096 |
| Groq Cloud (1 قنوات) | `canopylabs/orpheus-arabic-saudi` | `verified` | — | — | — | — | — | — | — | `official_doc` | Groq /models active=true; audio_tts endpoint |
| Groq Cloud (1 قنوات) | `canopylabs/orpheus-v1-english` | `verified` | — | — | — | — | — | — | — | `groq_v1_models` | Active in Groq /models (audio_tts) |
| Groq Cloud (1 قنوات) | `meta-llama/llama-prompt-guard-2-22m` | `verified` | 30 | 14,400 | 15,000 | — | — | — | 512 | `live_header` | Groq live headers: 14400 RPD, 15000 TPM (moderation) |
| Groq Cloud (1 قنوات) | `meta-llama/llama-prompt-guard-2-86m` | `verified` | 30 | 14,400 | 15,000 | — | — | — | 512 | `live_header` | Groq live headers: 14400 RPD, 15000 TPM (moderation) |
| Groq Cloud (1 قنوات) | `openai/gpt-oss-120b` | `verified` | 30 | 1,000 | 8,000 | — | — | 200,000 | 4,096 | `live_header` | Groq live headers: 1000 RPD, 8000 TPM; Groq docs: 30 RPM, 200k TPD |
| Groq Cloud (1 قنوات) | `openai/gpt-oss-20b` | `verified` | 30 | 1,000 | 8,000 | — | — | 200,000 | 4,096 | `live_header` | Groq live headers: 1000 RPD, 8000 TPM; Groq docs: 30 RPM, 200k TPD |
| Groq Cloud (1 قنوات) | `openai/gpt-oss-safeguard-20b` | `verified` | 30 | 1,000 | 2,000 | — | — | — | 1,024 | `live_header` | Groq live headers: 1000 RPD, 2000 TPM; moderation endpoint |
| Groq Cloud (1 قنوات) | `qwen/qwen3.8-27b` | `verified` | 30 | 1,000 | 8,000 | 7,000 | 1,000 | — | 950 | `live_header` | Groq live headers: 1000 RPD, 8000 TPM; DB 413/429 logs: ITPM=7000, OTPM=1000; Groq docs: 30 RPM |
| Groq Cloud (1 قنوات) | `whisper-large-v3` | `verified` | 20 | 2,000 | — | — | — | — | 448 | `official_doc` | Groq /models active=true; audio_stt endpoint |
| Groq Cloud (1 قنوات) | `whisper-large-v3-turbo` | `verified` | 20 | 2,000 | — | — | — | — | 448 | `official_doc` | Groq /models active=true; audio_stt endpoint |
| OpenRouter (5 قنوات) | `*` | `verified` | 20 | 50 | — | — | — | — | — | `auth_key` | OpenRouter /auth/key live: limit=50, used=8, remaining=42 |
| OpenRouter (5 قنوات) | `baidu/ernie-5.5-flash-preview:free` | `deprecated` | 0 | 0 | 0 | — | — | — | — | `error_learned` | OpenRouter 404: unavailable for free; paid version only |
| OpenRouter (5 قنوات) | `google/gemma-4-26b-a4b-it:free` | `verified` | — | — | — | — | — | — | 32,768 | `live_probe` | Shares channel-wide 50 RPD / 20 RPM pool; hit temporary upstream_provider_shared_pool 429 during probe |
| OpenRouter (5 قنوات) | `google/gemma-4-31b-it:free` | `verified` | — | — | — | — | — | — | 32,768 | `live_probe` | Shares channel-wide 50 RPD / 20 RPM pool; verified in /v1/models |
| OpenRouter (5 قنوات) | `google/lyria-3-clip-preview` | `disabled` | — | — | — | — | — | — | — | `ssot_catalog` | Audio music model |
| OpenRouter (5 قنوات) | `google/lyria-3-pro-preview` | `disabled` | — | — | — | — | — | — | — | `ssot_catalog` | Audio music model |
| OpenRouter (5 قنوات) | `inclusionai/ling-3.2-flash:free` | `deprecated` | 0 | 0 | — | — | — | — | — | `historical_logs` | Historical DB log entry; no longer listed |
| OpenRouter (5 قنوات) | `liquid/lfm-3-1.7b:free` | `verified` | — | — | — | — | — | — | 8,192 | `live_probe` | Shares channel-wide 50 RPD / 20 RPM pool; verified HTTP 200 on free key (CH#1) |
| OpenRouter (5 قنوات) | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | `verified` | — | — | — | — | — | — | 65,536 | `live_probe` | Shares channel-wide 50 RPD / 20 RPM pool; verified HTTP 200 on free key (CH#15) |
| OpenRouter (5 قنوات) | `nvidia/nemotron-3-ultra-550b-a55b:free` | `verified` | — | — | — | — | — | — | 65,536 | `live_probe` | Shares channel-wide 50 RPD / 20 RPM pool; verified working in DB logs |
| OpenRouter (5 قنوات) | `nvidia/nemotron-3.5-lightning:free` | `verified` | — | — | — | — | — | — | 65,536 | `live_probe` | Shares channel-wide 50 RPD / 20 RPM pool; verified working in DB logs |
| OpenRouter (5 قنوات) | `nvidia/nemotron-3.5-super-vl:free` | `verified` | — | — | — | — | — | — | 131,072 | `live_probe` | Shares channel-wide 50 RPD / 20 RPM pool; verified working in DB logs |
| OpenRouter (5 قنوات) | `openrouter/free` | `verified` | — | — | — | — | — | — | — | `live_probe` | Shares channel-wide 50 RPD / 20 RPM pool; verified HTTP 200 on free key (CH#16) |
| OpenRouter (5 قنوات) | `particle-ai/particle-1:free` | `verified` | — | — | — | — | — | — | 943,718 | `live_probe` | Shares channel-wide 50 RPD / 20 RPM pool; hit temporary upstream_provider_shared_pool 429 during probe |
| OpenRouter (5 قنوات) | `recursive/flint-v1.1:free` | `verified` | — | — | — | — | — | — | 235,929 | `live_probe` | Shares channel-wide 50 RPD / 20 RPM pool; verified HTTP 200 on free key (CH#1) |
| OpenRouter (5 قنوات) | `scaledown/toolcall:free` | `requires_tools` | — | — | — | — | — | — | 900,000 | `error_learned` | OpenRouter 400: requires a non-empty 'tools' array |
| OpenRouter (5 قنوات) | `stealth/tinsel-alpha` | `verified` | — | — | — | — | — | — | 943,718 | `live_probe` | Shares channel-wide 50 RPD / 20 RPM pool; verified HTTP 200 on free key (CH#18) |
| OpenRouter (5 قنوات) | `~recursive/flint-latest:free` | `disabled` | — | — | — | — | — | — | — | `ssot_catalog` | Alias of recursive/flint-v1.1:free |
| Google Gemini (9 قنوات) | `antigravity-preview-05-2026` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'interactions_api' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `antigravity-preview-09-2026` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'interactions_api' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `antigravity-preview-latest` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'interactions_api' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `aqa` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'qa_grounding' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `deep-research-max-preview-04-2026` | `quota_zero` | 0 | 0 | 0 | — | — | — | — | `error_learned` | Google 429 on free tier: quota exceeded / limit=0 |
| Google Gemini (9 قنوات) | `deep-research-preview-04-2026` | `quota_zero` | 0 | 0 | 0 | — | — | — | — | `error_learned` | Google 429 on free key (CH#10): Free Tier limit=0 |
| Google Gemini (9 قنوات) | `gemini-1.5-flash` | `deprecated` | 0 | 0 | — | — | — | — | — | `historical_logs` | Historical DB log entry; retired |
| Google Gemini (9 قنوات) | `gemini-2.5-computer-use-preview-10-2025` | `quota_zero` | 0 | 0 | 0 | — | — | — | — | `error_learned` | Google 429 on free tier: quota exceeded / limit=0 |
| Google Gemini (9 قنوات) | `gemini-2.5-flash` | `deprecated` | 0 | 0 | 0 | — | — | — | — | `error_learned` | Google 404 NOT_FOUND on free key (CH#4): no longer available to new users |
| Google Gemini (9 قنوات) | `gemini-2.5-flash-image` | `unverified` | — | — | — | — | — | — | — | `gemini_v1beta_models` | Discovered in /v1beta/models (image); not yet probed |
| Google Gemini (9 قنوات) | `gemini-2.5-flash-lite` | `deprecated` | 0 | 0 | 0 | — | — | — | — | `error_learned` | Google 404 NOT_FOUND on free key (CH#5): no longer available to new users |
| Google Gemini (9 قنوات) | `gemini-2.5-flash-native-audio-latest` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'live_bidi' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemini-2.5-flash-native-audio-preview-09-2025` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'live_bidi' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemini-2.5-flash-native-audio-preview-12-2025` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'live_bidi' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemini-2.5-flash-preview-tts` | `restricted` | — | — | — | — | — | — | — | `error_learned` | Endpoint kind 'audio_tts' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemini-2.5-pro` | `deprecated` | 0 | 0 | 0 | — | — | — | — | `error_learned` | Google 404 NOT_FOUND on free key (CH#9): no longer available to new users |
| Google Gemini (9 قنوات) | `gemini-2.5-pro-preview-tts` | `restricted` | — | — | — | — | — | — | — | `error_learned` | Endpoint kind 'audio_tts' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemini-3-flash-preview` | `verified` | — | — | — | — | — | — | 65,536 | `live_probe` | Verified HTTP 200 on free key (CH#13); exact RPM/RPD/TPM caps not emitted by Google /models |
| Google Gemini (9 قنوات) | `gemini-3-pro-image` | `unverified` | — | — | — | — | — | — | — | `gemini_v1beta_models` | Discovered in /v1beta/models (image); not yet probed |
| Google Gemini (9 قنوات) | `gemini-3-pro-image-preview` | `unverified` | — | — | — | — | — | — | — | `gemini_v1beta_models` | Discovered in /v1beta/models (image); not yet probed |
| Google Gemini (9 قنوات) | `gemini-3.1-flash-image` | `quota_zero` | 0 | 0 | 0 | — | — | — | — | `error_learned` | Google 429 on free tier: quota exceeded / limit=0 |
| Google Gemini (9 قنوات) | `gemini-3.1-flash-image-preview` | `unverified` | — | — | — | — | — | — | — | `gemini_v1beta_models` | Discovered in /v1beta/models (image); not yet probed |
| Google Gemini (9 قنوات) | `gemini-3.1-flash-lite` | `verified` | — | — | — | — | — | — | 65,536 | `live_probe` | Verified HTTP 200 on free key (CH#11); exact RPM/RPD/TPM caps not emitted by Google /models |
| Google Gemini (9 قنوات) | `gemini-3.1-flash-lite-image` | `unverified` | — | — | — | — | — | — | — | `gemini_v1beta_models` | Discovered in /v1beta/models (image); not yet probed |
| Google Gemini (9 قنوات) | `gemini-3.1-flash-lite-preview` | `verified` | — | — | — | — | — | — | 65,536 | `live_probe` | Verified HTTP 200 on free key (CH#12); exact RPM/RPD/TPM caps not emitted by Google /models |
| Google Gemini (9 قنوات) | `gemini-3.1-flash-live-preview` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'live_bidi' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemini-3.1-flash-tts-preview` | `restricted` | — | — | — | — | — | — | — | `error_learned` | Endpoint kind 'audio_tts' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemini-3.1-pro-preview` | `quota_zero` | 0 | 0 | 0 | — | — | — | — | `error_learned` | Google 429 on free key (CH#14): generate_content_free_tier_requests limit=0 |
| Google Gemini (9 قنوات) | `gemini-3.1-pro-preview-customtools` | `quota_zero` | 0 | 0 | 0 | — | — | — | — | `error_learned` | Google 429 on free key (CH#3): generate_content_free_tier_input_token_count limit=0 |
| Google Gemini (9 قنوات) | `gemini-3.5-flash` | `verified` | 15 | 20 | 250,000 | — | — | — | 65,536 | `error_learned` | Google 429 error_logs: generate_content_free_tier_requests limit=20 RPD; docs: 15 RPM / 250k TPM |
| Google Gemini (9 قنوات) | `gemini-3.5-flash-lite` | `verified` | 15 | — | 250,000 | — | — | — | 65,536 | `official_doc` | Observed up to 164 reqs/day on CH#12; Google docs baseline 15 RPM / 250k TPM; exact RPD cap not emitted in 429 |
| Google Gemini (9 قنوات) | `gemini-3.5-live-translate-preview` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'live_bidi' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemini-3.5-transcribe` | `verified` | — | — | — | — | — | — | 32,768 | `live_probe` | Verified HTTP 200 on free key (audio_stt) |
| Google Gemini (9 قنوات) | `gemini-3.5-transcribe-live` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'live_bidi' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemini-3.6-flash` | `verified` | — | — | — | — | — | — | 65,536 | `live_probe` | Verified HTTP 200 on free key (CH#5); exact RPM/RPD/TPM caps not emitted by Google /models |
| Google Gemini (9 قنوات) | `gemini-3.7-flash` | `unverified` | — | — | — | — | — | — | 65,536 | `live_probe` | Inconclusive: ReadTimeout (40s) during probe on CH#3; requires longer probe |
| Google Gemini (9 قنوات) | `gemini-3.8-flash` | `verified` | 15 | 20 | 250,000 | — | — | — | 65,536 | `error_learned` | Google 429 error_logs: generate_content_free_tier_requests limit=20 RPD; docs: 15 RPM / 250k TPM |
| Google Gemini (9 قنوات) | `gemini-3.8-flash-lite-tts` | `restricted` | — | — | — | — | — | — | — | `error_learned` | Endpoint kind 'audio_tts' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemini-3.8-flash-tts` | `restricted` | — | — | — | — | — | — | — | `error_learned` | Endpoint kind 'audio_tts' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemini-3.8-live` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'live_bidi' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemini-3.8-live-extended-thinking` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'live_bidi' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemini-4-argon` | `deprecated` | 0 | 0 | 0 | — | — | — | — | `error_learned` | Google 404 NOT_FOUND on free key (CH#13): no longer available to new users |
| Google Gemini (9 قنوات) | `gemini-4-carbon` | `quota_zero` | 0 | 0 | 0 | — | — | — | — | `error_learned` | Google 429 on free key (CH#12): generate_content_free_tier_input_token_count limit=0 |
| Google Gemini (9 قنوات) | `gemini-4-hydrogen` | `verified` | — | — | — | — | — | — | 65,536 | `live_probe` | Verified HTTP 200 on free key (CH#11); exact RPM/RPD/TPM caps not emitted by Google /models |
| Google Gemini (9 قنوات) | `gemini-4-live` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'live_bidi' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemini-4-live-translate` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'live_bidi' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemini-4-neon` | `quota_zero` | 0 | 0 | 0 | — | — | — | — | `error_learned` | Google 429 on free key (CH#10): generate_content_free_tier_requests limit=0 |
| Google Gemini (9 قنوات) | `gemini-decision-1` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'decision' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemini-embedding-001` | `verified` | — | — | — | — | — | — | 1 | `live_probe` | Verified HTTP 200 on free key (embedding) |
| Google Gemini (9 قنوات) | `gemini-embedding-2` | `verified` | — | — | — | — | — | — | 1 | `live_probe` | Verified HTTP 200 on free key (embedding) |
| Google Gemini (9 قنوات) | `gemini-embedding-2-preview` | `verified` | — | — | — | — | — | — | 1 | `live_probe` | Verified HTTP 200 on free key (embedding) |
| Google Gemini (9 قنوات) | `gemini-flash-latest` | `disabled` | — | — | — | — | — | — | — | `ssot_catalog` | Alias of gemini-3.5-flash; disabled to prevent duplicate quota tracking |
| Google Gemini (9 قنوات) | `gemini-flash-lite-latest` | `disabled` | — | — | — | — | — | — | — | `ssot_catalog` | Alias of gemini-3.5-flash-lite; disabled to prevent duplicate quota tracking |
| Google Gemini (9 قنوات) | `gemini-nano-banana-2.1` | `unverified` | — | — | — | — | — | — | — | `gemini_v1beta_models` | Discovered in /v1beta/models (image); not yet probed |
| Google Gemini (9 قنوات) | `gemini-omni-1.1-flash` | `quota_zero` | 0 | 0 | 0 | — | — | — | — | `error_learned` | Google 429 on free key (CH#3): generate_content_free_tier_input_token_count limit=0 |
| Google Gemini (9 قنوات) | `gemini-omni-1.2-flash` | `quota_zero` | 0 | 0 | 0 | — | — | — | — | `error_learned` | Google 429 on free key (CH#14): generate_content_free_tier_requests limit=0 |
| Google Gemini (9 قنوات) | `gemini-omni-flash-preview` | `quota_zero` | 0 | 0 | 0 | — | — | — | — | `error_learned` | Google 429 on free tier: quota exceeded / limit=0 |
| Google Gemini (9 قنوات) | `gemini-pro-latest` | `disabled` | — | — | — | — | — | — | — | `ssot_catalog` | Alias of gemini-3.1-pro-preview; disabled to prevent duplicate quota tracking |
| Google Gemini (9 قنوات) | `gemini-robotics-er-2-preview` | `verified` | — | — | — | — | — | — | 65,536 | `live_probe` | Verified HTTP 200 on free key (robotics) |
| Google Gemini (9 قنوات) | `gemini-robotics-er-2-streaming-preview` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'live_bidi' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `gemma-4-26b-a4b-it` | `verified` | — | — | — | — | — | — | 32,768 | `live_probe` | Verified HTTP 200 on free key (CH#9); exact RPM/RPD/TPM caps not emitted by Google /models |
| Google Gemini (9 قنوات) | `gemma-4-31b-it` | `verified` | — | — | — | — | — | — | 32,768 | `live_probe` | Verified HTTP 200 on free key (CH#5); exact RPM/RPD/TPM caps not emitted by Google /models |
| Google Gemini (9 قنوات) | `genie-4` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'world_gen' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `lyria-3-clip-preview` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'audio_music' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `lyria-3-pro-preview` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'audio_music' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `lyria-3.5` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'audio_music' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `lyria-realtime-exp` | `disabled` | — | — | — | — | — | — | — | `protocol_incompatible` | Endpoint kind 'audio_music' incompatible with standard /chat/completions |
| Google Gemini (9 قنوات) | `nano-banana-pro-preview` | `unverified` | — | — | — | — | — | — | — | `gemini_v1beta_models` | Discovered in /v1beta/models (image); not yet probed |

> **إجمالي صفوف `channel_model_limits` الموثّقة في القاعدة:** `713` صفاً عبر `15` قناة.

---

## 5. الحالة الحية للرصيد (`quota_runtime_state`)

| القناة (`channel_id`) | النموذج / النطاق | الحالة | المتبقي يومياً (`RPD`) | المتبقي بالدقيقة (`RPM`) | التصفير التالي | السبب / آخر فحص |
| :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| `1` [OpenRouter #01] royale.husam3@gmail.com | `*` | `OK` | 42 | 20 | `2026-12-08T00:00:00+00:00` | OpenRouter /auth/key live: remaining=42/50, used=8 |
| `15` [OpenRouter #02] omer1 | `*` | `OK` | 42 | 20 | `2026-12-08T00:00:00+00:00` | OpenRouter /auth/key live: remaining=42/50, used=8 |
| `16` [OpenRouter #03] omer2 | `*` | `OK` | 41 | 20 | `2026-12-08T00:00:00+00:00` | OpenRouter /auth/key live: remaining=41/50, used=9 |
| `17` [OpenRouter #04] omer3 | `*` | `OK` | 43 | 20 | `2026-12-08T00:00:00+00:00` | OpenRouter /auth/key live: remaining=43/50, used=7 |
| `18` [OpenRouter #05] omer4 | `*` | `OK` | 44 | 20 | `2026-12-08T00:00:00+00:00` | OpenRouter /auth/key live: remaining=44/50, used=6 |
