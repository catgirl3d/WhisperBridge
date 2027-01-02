# WhisperBridge Changelog

What users notice, newest version first. The section of a version becomes the description of its release on GitHub.

## v1.2.10 (unreleased)

- Added a Custom provider: any service with an OpenAI-compatible API (OpenRouter, a local server, a proxy) can now be used by entering its Base URL, API key and models in the settings.
- The translator window says right away that no model is selected. It used to fail only after a click on Translate.
- The app is ready about two seconds sooner after the start: it connects only to the provider you use, and does it in the background.
- Saving the API settings no longer freezes the window for a second or two.
- "Auto-translate EN ↔ RU" chooses the right direction for short and mixed texts. Some Russian phrases used to be taken for Ukrainian, and an English text with a Chinese character for Chinese.
- With "Auto" as the source, the model recognizes the language itself. The app used to guess it from lists of words.
- Rewriting in a style keeps the language of the text. The app could name a wrong one to the model.
- Removed the "Language" label from the translator window: it was that guess, and often wrong.
- Added French to the language list.

## v1.2.9 — 2026-12-24

- Google: added a reasoning effort setting for Gemini 3 and newer. `low` is still the default, and `medium` and `high` think longer about difficult texts.
- The translator window keeps its text and translation when you close it and open it again.
- The button that swaps languages is off while the source is "Auto". It used to set the same language twice.
- Pressing the OCR hotkey again while you select an area no longer starts over with a darkened picture.
- The view settings of the translator apply at once to all its open windows.
- The languages no longer move aside when you switch the compact view on.
- "Hide right-side buttons" can be chosen only in the compact view. It never did anything in the full one.
- Settings: the Google vision model can be chosen from a list, like the OpenAI one.
- Settings: a model you typed is no longer lost when you look at another provider before saving.
- Settings: a model field can no longer be saved empty. Recognition used to fail afterwards.

---

- Google: додано налаштування reasoning effort для Gemini 3 і новіших. За замовчуванням і далі `low`, а `medium` і `high` довше думають над складними текстами.
- Вікно перекладача зберігає текст і переклад, коли його закрити й відкрити знову.
- Кнопка обміну мов вимкнена, поки джерело «Auto». Раніше вона ставила ту саму мову двічі.
- Повторне натискання сполучення OCR під час виділення більше не починає все заново із затемненою картинкою.
- Налаштування вигляду перекладача одразу діють на всі його відкриті вікна.
- Мови більше не з'їжджають убік, коли вмикаєш компактний вигляд.
- «Hide right-side buttons» можна вибрати лише в компактному вигляді. У звичайному ця галочка ніколи нічого не робила.
- Налаштування: модель Google для розпізнавання можна вибрати зі списку, як і для OpenAI.
- Налаштування: набрана модель більше не губиться, якщо перед збереженням заглянути до іншого провайдера.
- Налаштування: поле моделі більше не можна зберегти порожнім. Раніше після цього ламалося розпізнавання.

## v1.2.8 — 2026-12-24

- Google: the new API keys (they start with `AQ.`) are accepted now, and Gemini 4 works in full.
- Model lists show the newest models first and hide the ones that cannot translate.
- Answers of new models are no longer cut off. If a model does stop early, the app says so.
- OCR reads small text better on scaled monitors (125–150 %), and the selection shows its size.
- Added a reasoning effort setting for OpenAI.
- Errors show the real reason in the provider's own words. Fixed a rare freeze and minutes-long retries.
- Texts and screenshots are no longer written to the log.
- The app can update itself from now on: at startup or in Settings > General. This version still has to be downloaded by hand.

---

- Google: нові API-ключі (починаються з `AQ.`) тепер приймаються, а Gemini 4 працює повноцінно.
- У списках найновіші моделі стоять першими, а ті, що не вміють перекладати, приховано.
- Відповіді нових моделей більше не обрізаються. Якщо модель зупинилася завчасно, програма про це скаже.
- OCR краще читає дрібний текст на моніторах із масштабом 125–150 %, а виділення показує свій розмір.
- Додано налаштування reasoning effort для OpenAI.
- Помилки показують справжню причину словами провайдера. Виправлено рідкісне зависання та повтори запитів, що тривали хвилинами.
- Тексти та знімки екрана більше не потрапляють у журнал.
- Відтепер програма вміє оновлюватися сама: під час запуску або в Settings > General. Цю версію ще треба завантажити вручну.
