import requests, json, time

BASE = 'http://127.0.0.1:5001'

print("=== PARSING IN-N-OUT MENU ===")
with open('uploads/innout.jpg', 'rb') as f:
    resp = requests.post(f'{BASE}/upload', files={'image': ('innout.jpg', f, 'image/jpeg')}, timeout=60)

data = resp.json()
dishes = data['dishes']

print(f"Extracted {len(dishes)} dishes:\n")
print(f"{'#':<3} {'Name':<25} {'Category':<10} {'Price':<15} {'Search Query'}")
print("-" * 110)
for i, d in enumerate(dishes, 1):
    print(f"{i:<3} {d['name']:<25} {d['category']:<10} {str(d.get('price','')):<15} {d['search_query']}")

print(f"\n=== IMAGE RETRIEVAL (with AI validation) ===\n")
print(f"{'#':<3} {'Dish':<25} {'Source':<18} {'Score':<6} {'URL'}")
print("-" * 130)

for i, d in enumerate(dishes, 1):
    resp = requests.get(f"{BASE}/dish-image",
        params={'query': d['search_query'], 'dish': d['name']}, timeout=120)
    img = resp.json()
    score = img.get('relevance_score', '?')
    url = img.get('image_url', '')
    source = img.get('source', '?')
    # Truncate generated URLs for readability
    url_display = url if not url.startswith('/generated/') else f"[AI GENERATED: {BASE}{url}]"
    print(f"{i:<3} {d['name']:<25} {source:<18} {str(score):<6} {url_display}")
    time.sleep(0.5)

print(f"\n=== VERIFY IMAGES IN BROWSER ===")
print(f"App running at: {BASE}")
print(f"Upload the In-N-Out menu at {BASE} and check the visual gallery.")
print(f"\nDirect image links for manual review:")
for i, d in enumerate(dishes, 1):
    resp = requests.get(f"{BASE}/dish-image",
        params={'query': d['search_query'], 'dish': d['name']}, timeout=30)
    img = resp.json()
    url = img.get('image_url', '')
    if url.startswith('/generated/'):
        url = f"{BASE}{url}"
    print(f"  {d['name']}: {url}")
