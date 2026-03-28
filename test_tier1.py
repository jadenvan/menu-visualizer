import time, json, requests

start = time.time()

# Step 1: Upload menu image
print('=== STEP 1: Uploading menu image ===')
with open('uploads/innout.jpg', 'rb') as f:
    resp = requests.post('http://127.0.0.1:5001/upload', files={'image': ('innout.jpg', f, 'image/jpeg')})

parse_time = time.time() - start
print(f'Parse time: {parse_time:.1f}s')
print(f'Status: {resp.status_code}')

data = resp.json()
if 'error' in data:
    print(f'ERROR: {data["error"]}')
    exit(1)

dishes = data['dishes']
print(f'Found {len(dishes)} dishes:')
print()

for i, d in enumerate(dishes):
    dietary_str = ', '.join(d.get('dietary', [])) if d.get('dietary') else 'none'
    print(f'  {i+1}. {d["name"]}')
    print(f'     Category: {d["category"]} | Price: {d.get("price", "N/A")} | Dietary: {dietary_str}')
    print(f'     Description: {d.get("description", "N/A")}')
    print()

# Step 2: Generate images
print('=== STEP 2: Generating images ===')
image_results = []
for i, dish in enumerate(dishes):
    t0 = time.time()
    url = (
        f'http://127.0.0.1:5001/dish-image'
        f'?dish={requests.utils.quote(dish["name"])}'
        f'&description={requests.utils.quote(dish.get("description", ""))}'
        f'&style=photorealistic'
    )
    resp = requests.get(url)
    img_data = resp.json()
    elapsed = time.time() - t0

    source = img_data.get('source', 'unknown')
    img_url = img_data.get('image_url', '')
    full_url = f'http://127.0.0.1:5001{img_url}' if img_url else 'NONE'

    print(f'  {i+1}. {dish["name"]}: source={source}, time={elapsed:.1f}s')
    print(f'     URL: {full_url}')
    image_results.append({'dish': dish['name'], 'source': source, 'url': full_url, 'time': elapsed})

total = time.time() - start
print()
print(f'=== TOTAL TIME: {total:.1f}s ===')
print(f'=== App URL: http://127.0.0.1:5001 ===')
print()
print('=== ALL GENERATED IMAGE URLS ===')
for r in image_results:
    print(f'  {r["dish"]}: {r["url"]}')
