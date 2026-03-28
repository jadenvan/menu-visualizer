# Menu Visualizer

Upload a restaurant menu photo → AI extracts every dish → see them all visualized with real food photography.

## Architecture
Menu Photo → Gemini 2.5 Flash (multimodal extraction) → Structured JSON → Pexels/Unsplash (image search) → Imagen 4 (AI generation fallback) → Interactive Gallery

## Tech Stack
- **Backend:** Python/Flask
- **AI:** Google Gemini 2.5 Flash (vision + text), Imagen 4 (image generation)
- **Images:** Pexels API, Unsplash API
- **Frontend:** HTML/CSS/JS, Bootstrap 5

## Setup
1. Clone repo
2. `python -m venv venv && source venv/bin/activate`
3. `pip install -r requirements.txt`
4. Copy `.env.example` to `.env` and fill in API keys
5. `python app.py`

## API Keys Needed
- [Google AI Studio](https://aistudio.google.com/) — Gemini + Imagen
- [Pexels](https://www.pexels.com/api/) — Image search
- [Unsplash](https://unsplash.com/developers) — Image search backup
