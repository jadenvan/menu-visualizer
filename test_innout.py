import requests, json, time

BASE = 'http://127.0.0.1:5001'

# Parse In-N-Out menu
print("=== PARSING IN-N-OUT MENU ===")
with open('uploads/innout.jpg', 'rb') as f:
    resp = requests.post(f'{BASE}/upload', files={'image': ('innout.jpg', f, 'image/jpeg')}, timeout=60)

print(f"Status: {resp.status_code}")
data = resp.json()

if 'error' in data:
    print(f"ERROR: {data['error']}")
    exit(1)

dishes = data['dishes']
print(f"\nExtracted {len(dishes)} dishes:\n")
print(f"{'#':<3} {'Name':<25} {'Category':<12} {'Price':<15} {'Search Query'}")
print("-" * 100)
for i, d in enumerate(dishes, 1):
    print(f"{i:<3} {d['name']:<25} {d['category']:<12} {str(d.get('price','')):<15} {d['search_query']}")

# Check for problems
print("\n=== QUALITY CHECKS ===")
names = [d['name'] for d in dishes]
issues = []
for n in names:
    if any(sz in n.upper().split() for sz in ['S','M','L','XL','SM','MED','LG','SMALL','MEDIUM','LARGE']):
        issues.append(f"SIZE VARIANT: {n}")
    if n.upper() == n and len(n) > 3:
        issues.append(f"ALL CAPS: {n}")
    if ',' in n and ' and ' in n.lower():
        issues.append(f"COMBO: {n}")

dupes = [n for n in names if names.count(n) > 1]
if dupes:
    issues.append(f"DUPLICATES: {set(dupes)}")

if issues:
    print("PROBLEMS FOUND:")
    for iss in issues:
        print(f"  ❌ {iss}")
else:
    print("✅ All name quality checks pass")

# Fetch images and validate
print(f"\n=== IMAGE RETRIEVAL ===\n")
print(f"{'Dish':<25} {'Source':<12} {'Relevant?':<10} {'URL (truncated)'}")
print("-" * 100)

results = []
for d in dishes:
    resp = requests.get(f"{BASE}/dish-image", 
        params={'query': d['search_query'], 'dish': d['name']}, timeout=15)
    img = resp.json()
    
    # Ask Gemini if image matches (only for non-placeholder, non-generated)
    relevant = "skip"
    if img.get('source') in ('pexels', 'unsplash'):
        try:
            import google.genai as genai_check
            # We'll check relevance manually — just log the URL
            relevant = "CHECK"
        except:
            relevant = "CHECK"
    
    url_short = img.get('image_url', '')[:60]
    print(f"{d['name']:<25} {img.get('source','?'):<12} {relevant:<10} {url_short}")
    results.append({'dish': d['name'], 'source': img.get('source'), 'url': img.get('image_url')})
    time.sleep(0.3)  # respect rate limits

# Summary
sources = {}
for r in results:
    s = r['source']
    sources[s] = sources.get(s, 0) + 1
print(f"\nSource distribution: {sources}")
print(f"\n=== DONE === Open these URLs in browser to visually verify image accuracy:")
for r in results:
    if r['source'] in ('pexels', 'unsplash'):
        print(f"  {r['dish']}: {r['url']}")
