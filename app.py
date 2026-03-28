import os
import uuid
import json
import requests
from flask import Flask, render_template, request, jsonify, send_from_directory
from flask_cors import CORS
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()
app = Flask(__name__)
CORS(app)

# === CONFIG ===
GEMINI_API_KEY = os.getenv('GEMINI_API_KEY')
MOCK_MODE = os.getenv('MOCK_MODE', 'false').lower() == 'true'

UPLOAD_FOLDER = 'uploads'
GENERATED_FOLDER = 'generated'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(GENERATED_FOLDER, exist_ok=True)

ALLOWED_EXTENSIONS = {'jpg', 'jpeg', 'png', 'webp', 'heic', 'gif'}
MIME_MAP = {
    '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png',
    '.webp': 'image/webp', '.heic': 'image/heic', '.gif': 'image/gif'
}

gemini_client = genai.Client(api_key=GEMINI_API_KEY)
image_cache = {}

# === MENU PARSING ===

MENU_PROMPT = """You are a menu analysis expert. Extract all distinct food and drink items from this restaurant menu image.

RULES:
1. NORMALIZE: Clean each name to its common recognizable form. Title case. Remove size variants (S/M/L/XL), item numbers, codes.
2. DEDUPLICATE: Same item in multiple sizes = ONE entry with price range.
3. SPLIT COMBOS: Extract individual items, not the combo itself.
4. SKIP: Headers, branding, slogans, legal text, descriptions, modifiers, toppings.
5. DIETARY: Detect dietary attributes from item name, description, or menu symbols. Only include tags you are reasonably confident about.

Return a JSON array:
[
  {
    "name": "clean dish name",
    "category": "main" | "appetizer" | "side" | "dessert" | "drink" | "other",
    "price": "$X.XX or $X.XX-$Y.YY or null",
    "dietary": ["vegan", "vegetarian", "gluten-free", "spicy", "contains-nuts", "dairy-free", "halal", "kosher"],
    "description": "brief 5-10 word visual description of what this dish looks like when served"
  }
]

dietary should be an empty array [] if no dietary attributes are confidently detectable.
description should focus on APPEARANCE: colors, textures, vessel/plate, garnishes. This will be used to generate an image.
Do NOT infer items not visible in the image."""

class RateLimitError(Exception):
    """Raised when Gemini returns 429."""
    def __init__(self, retry_after=60):
        self.retry_after = retry_after
        super().__init__(f'Rate limited — retry after {retry_after}s')


def get_client(req):
    """Use the user's own Gemini key if provided, else the server key."""
    user_key = req.headers.get('X-Gemini-Key', '').strip()
    if user_key:
        return genai.Client(api_key=user_key)
    return gemini_client


def parse_menu(image_bytes, mime_type, client):
    try:
        response = client.models.generate_content(
            model='gemini-2.5-flash',
            contents=[
                types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                MENU_PROMPT
            ],
            config=types.GenerateContentConfig(
                response_mime_type='application/json',
                temperature=0.0,
            )
        )
    except Exception as e:
        err_str = str(e)
        if '429' in err_str or 'RESOURCE_EXHAUSTED' in err_str:
            raise RateLimitError()
        if '400' in err_str or 'API_KEY_INVALID' in err_str or 'invalid' in err_str.lower():
            raise ValueError('Invalid API key — check your Gemini key and try again.')
        raise

    dishes = json.loads(response.text)
    if not isinstance(dishes, list):
        return []
    validated = []
    for d in dishes:
        if isinstance(d, dict) and d.get('name'):
            validated.append({
                'name': d.get('name', ''),
                'category': d.get('category', 'other'),
                'price': d.get('price'),
                'dietary': d.get('dietary', []),
                'description': d.get('description', d.get('name', '')),
            })
    return validated

# === STYLE CONFIGS ===

STYLE_PROMPTS = {
    'photorealistic': {
        'prefix': 'Professional food photography.',
        'style': 'Shot with a Canon EOS R5, 85mm macro lens, f/2.8 aperture. Warm natural window lighting from the left, shallow depth of field, clean white marble surface, subtle shadow. Restaurant-quality plating on a simple white ceramic plate.',
        'negative': 'Do not include text, watermarks, logos, hands, people, or utensils outside the frame.'
    },
    'watercolor': {
        'prefix': 'Beautiful watercolor painting of food.',
        'style': 'Delicate watercolor illustration style with soft edges, visible brush strokes, gentle color bleeding, light paper texture showing through. Muted warm color palette with pops of vibrant color on the food. Artistic and elegant, like a high-end cookbook illustration.',
        'negative': 'Do not include text, watermarks, or photographic elements.'
    },
    'ghibli': {
        'prefix': 'Studio Ghibli anime style food illustration.',
        'style': 'Warm, inviting anime art style inspired by Studio Ghibli films. Rich saturated colors, soft cel shading, gentle highlights, slightly rounded and idealized food shapes. Cozy atmosphere with warm golden lighting. The food should look impossibly delicious and comforting, as if from a Miyazaki film.',
        'negative': 'Do not include text, characters, or watermarks.'
    },
    'sketch': {
        'prefix': 'Hand-drawn food sketch illustration.',
        'style': 'Detailed pen and ink sketch with crosshatching for shadows. Black ink lines on cream/white paper with minimal color accents — just hints of the food\'s natural colors using colored pencil or light watercolor wash. Architectural illustration quality, like a talented artist\'s food journal.',
        'negative': 'Do not include text or watermarks.'
    }
}


def generate_dish_image(dish_name, description, client, style='photorealistic'):
    """Generate a food image using AI in the specified style"""
    style_config = STYLE_PROMPTS.get(style, STYLE_PROMPTS['photorealistic'])

    prompt = (
        f"{style_config['prefix']} "
        f"A single serving of {dish_name}: {description}. "
        f"{style_config['style']} "
        f"{style_config['negative']}"
    )

    # Try Imagen 4 first (best quality, 70 RPD)
    if style == 'photorealistic':
        try:
            response = client.models.generate_images(
                model='imagen-4.0-generate-001',
                prompt=prompt,
                config=types.GenerateImagesConfig(number_of_images=1)
            )
            if response.generated_images:
                img_bytes = response.generated_images[0].image.image_bytes
                filename = f'{uuid.uuid4().hex}.png'
                filepath = os.path.join(GENERATED_FOLDER, filename)
                with open(filepath, 'wb') as f:
                    f.write(img_bytes)
                return {'image_url': f'/generated/{filename}', 'source': 'imagen-4', 'attribution': 'AI Generated'}
        except Exception:
            pass

    # Gemini Flash Image (all styles, 2000 RPD)
    try:
        response = client.models.generate_content(
            model='gemini-2.5-flash-image',
            contents=prompt,
            config=types.GenerateContentConfig(response_modalities=['IMAGE'])
        )
        for part in response.candidates[0].content.parts:
            if hasattr(part, 'inline_data') and part.inline_data:
                img_bytes = part.inline_data.data
                filename = f'{uuid.uuid4().hex}.png'
                filepath = os.path.join(GENERATED_FOLDER, filename)
                with open(filepath, 'wb') as f:
                    f.write(img_bytes)
                return {'image_url': f'/generated/{filename}', 'source': 'gemini-flash-image', 'attribution': 'AI Generated'}
    except Exception as e:
        print(f"Image generation failed for {dish_name}: {e}")

    return None

# === MOCK DATA ===

MOCK_DISHES = [
    {'name': 'Pad Thai', 'category': 'main', 'price': '$14', 'dietary': ['gluten-free'], 'description': 'rice noodles with shrimp, peanuts, lime wedge on white plate'},
    {'name': 'Tom Yum Soup', 'category': 'appetizer', 'price': '$8', 'dietary': ['spicy'], 'description': 'spicy red broth with shrimp, mushrooms, lemongrass in ceramic bowl'},
    {'name': 'Mango Sticky Rice', 'category': 'dessert', 'price': '$7', 'dietary': ['vegan', 'gluten-free'], 'description': 'sliced golden mango with sticky rice and coconut cream drizzle'},
    {'name': 'Thai Iced Tea', 'category': 'drink', 'price': '$4', 'dietary': [], 'description': 'bright orange iced tea with cream swirl in tall glass'},
    {'name': 'Green Curry', 'category': 'main', 'price': '$15', 'dietary': ['spicy'], 'description': 'green curry with chicken, basil, bamboo shoots in bowl with rice'},
]

# === ROUTES ===

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/upload', methods=['POST'])
def handle_upload():
    try:
        if 'image' not in request.files:
            return jsonify({'error': 'No image provided'}), 400
        file = request.files['image']
        if not file.filename:
            return jsonify({'error': 'No file selected'}), 400

        ext = os.path.splitext(file.filename)[1].lower()
        if ext.lstrip('.') not in ALLOWED_EXTENSIONS:
            return jsonify({'error': f'Invalid file type. Allowed: {", ".join(ALLOWED_EXTENSIONS)}'}), 400

        # Save
        filename = f'{uuid.uuid4().hex}{ext}'
        filepath = os.path.join(UPLOAD_FOLDER, filename)
        file.save(filepath)

        # Validate file size — reject tiny/empty files
        file_size = os.path.getsize(filepath)
        if file_size < 100:
            os.remove(filepath)
            return jsonify({'error': 'File too small or empty — upload a valid image'}), 400

        if MOCK_MODE:
            os.remove(filepath)
            return jsonify({'dishes': MOCK_DISHES})

        # Parse with Gemini
        client = get_client(request)
        with open(filepath, 'rb') as f:
            image_bytes = f.read()
        mime_type = MIME_MAP.get(ext, 'image/jpeg')
        dishes = parse_menu(image_bytes, mime_type, client)

        # Cleanup
        os.remove(filepath)

        if not dishes:
            return jsonify({'error': 'No dishes found in image'}), 404

        return jsonify({'dishes': dishes})

    except RateLimitError as e:
        return jsonify({'error': 'API rate limit exceeded. Please wait a minute and try again.',
                        'retry_after': e.retry_after}), 503
    except Exception as e:
        return jsonify({'error': f'Processing failed: {str(e)}'}), 500

@app.route('/dish-image')
def get_dish_image():
    dish_name = request.args.get('dish', '').strip()
    description = request.args.get('description', '').strip()
    style = request.args.get('style', 'photorealistic').strip().lower()

    if not dish_name:
        return jsonify({'error': 'No dish name provided'}), 400

    if style not in STYLE_PROMPTS:
        style = 'photorealistic'

    # Cache key includes style so switching styles generates new images
    cache_key = f"{dish_name.lower()}_{style}"

    if cache_key in image_cache:
        return jsonify(image_cache[cache_key])

    if MOCK_MODE:
        result = {'image_url': '', 'source': 'mock', 'attribution': 'Mock Mode'}
        image_cache[cache_key] = result
        return jsonify(result)

    client = get_client(request)
    result = generate_dish_image(dish_name, description or dish_name, client, style)

    if not result:
        result = {'image_url': '', 'source': 'failed', 'attribution': ''}

    image_cache[cache_key] = result
    return jsonify(result)

@app.route('/demo')
def get_demo():
    demo_path = os.path.join('static', 'demo', 'demo.json')
    with open(demo_path) as f:
        return jsonify(json.load(f))

@app.route('/generated/<filename>')
def serve_generated(filename):
    return send_from_directory(GENERATED_FOLDER, filename)

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(debug=True, host='0.0.0.0', port=port)
