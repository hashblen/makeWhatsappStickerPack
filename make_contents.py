import os
import json
import shutil
import re
from PIL import Image
import numpy as np
from scipy.ndimage import binary_dilation, gaussian_filter
import math

# -----------------------
# CONFIG
# -----------------------
input_folder = r"PATH_HERE"
output_folder = "whatsapp_pack"
pack_name = "NAME"
author_name = "AUTHOR"
emoji_for_all = ["❤️"]
stickers_per_pack = 30
resize_sticker_size = 512
resize_tray_size = 96

# Max sizes in KB
MAX_STATIC_SIZE = 100
MAX_ANIM_SIZE = 500
MAX_TRAY_SIZE = 50
SKIP_MULTIPLIER_STATIC = 16
SKIP_MULTIPLIER_ANIM = 16

MAX_STATIC_SIZE_BYTES = MAX_STATIC_SIZE * 1024
MAX_ANIM_SIZE_BYTES = MAX_ANIM_SIZE * 1024

if os.path.exists(output_folder):
    shutil.rmtree(output_folder)
os.makedirs(output_folder, exist_ok=True)

def sanitize_filename(filename, used_names):
    name, ext = os.path.splitext(filename)
    safe_name = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', name)

    candidate = safe_name
    counter = 1
    while candidate + ext in used_names:
        candidate = f"{safe_name}_{counter}"
        counter += 1

    used_names.add(candidate + ext)
    return candidate + ext

def resize_and_pad(im, target_size=512):
    im = im.convert("RGBA")
    w, h = im.size
    scale = target_size / max(w, h)
    new_w = int(w * scale)
    new_h = int(h * scale)
    im_resized = im.resize((new_w, new_h), Image.Resampling.LANCZOS)

    alpha = np.array(im_resized.split()[3])
    alpha = (alpha >= 192).astype(np.uint8) * 255
    im_resized.putalpha(Image.fromarray(alpha))

    canvas = Image.new("RGBA", (target_size, target_size), (0, 0, 0, 0))
    canvas.paste(im_resized, ((target_size - new_w)//2, (target_size - new_h)//2))
    return canvas

def add_white_stroke(im, stroke_width=8, smooth_sigma=4, thresh=0.7):
    im = im.convert("RGBA")
    alpha = np.array(im.split()[3])
    mask = alpha > 0
    dilated_mask = binary_dilation(mask, iterations=stroke_width) if stroke_width > 0 else mask
    blurred = gaussian_filter(dilated_mask.astype(float), sigma=smooth_sigma) if smooth_sigma > 0 else dilated_mask.astype(float)
    stroke_mask = (blurred > thresh).astype(np.uint8) * 255

    stroke_layer = Image.new("RGBA", im.size, (255, 255, 255, 0))
    stroke_layer.putalpha(Image.fromarray(stroke_mask))
    final = Image.new("RGBA", im.size, (0, 0, 0, 0))
    final.paste(stroke_layer, (0, 0))
    final.paste(im, (0, 0), mask=im.split()[3])
    return final

def save_static_webp(im, output_path, max_size_kb=MAX_STATIC_SIZE):
    quality = 90
    while True:
        im.save(output_path, format="WEBP", quality=quality, method=6, lossless=False)
        size_kb = os.path.getsize(output_path) / 1024
        if size_kb <= max_size_kb or quality <= 10:
            print(f"Saved as quality {quality}")
            break
        quality -= 10

def save_animated_webp(frames, output_path, duration, max_size_kb=MAX_ANIM_SIZE):
    quality = 90
    max_attempts = 10
    attempts = 0
    while attempts < max_attempts:
        try:
            frames[0].save(
                output_path,
                save_all=True,
                append_images=frames[1:],
                duration=duration,
                loop=0,
                format="WEBP",
                quality=quality,
                method=6,
                lossless=False
            )
        except Exception as e:
            print(f"Error saving animated {output_path}: {e}")
            return False

        size_kb = os.path.getsize(output_path) / 1024
        if size_kb <= max_size_kb or quality <= 10:
            if size_kb > max_size_kb:
                print(f"Skipping {output_path}: could not compress below {max_size_kb}KB")
                os.remove(output_path)
                return False
            print(f"Saved as quality {quality}")
            return True

        quality -= 10
        attempts += 1
    print(f"Skipping {output_path}: exceeded max attempts")
    return False

def create_tray_image(input_path, output_path, max_size_kb=MAX_TRAY_SIZE, tray_size=96):
    im = Image.open(input_path)
    tray = resize_and_pad(im.convert("RGBA"), target_size=tray_size)
    quality = 90
    while True:
        tray.save(output_path, format="WEBP", quality=quality, method=6, lossless=False)
        if os.path.getsize(output_path)/1024 <= max_size_kb or quality <= 10:
            break
        quality -= 10

webp_files = [f for f in os.listdir(input_folder) if f.lower().endswith(".webp")]
webp_files.sort()

static_files = []
animated_files = []

print("Scanning stickers and filtering by estimated resized file size...")
for f in webp_files:
    input_path = os.path.join(input_folder, f)
    try:
        im = Image.open(input_path)
        w, h = im.size
        scale = resize_sticker_size / max(w, h)
        new_pixels = int(w * scale) * int(h * scale)
        old_pixels = w * h
        size_bytes = os.path.getsize(input_path)
        estimated_size = int(size_bytes * (new_pixels / old_pixels))

        animated = getattr(im, "is_animated", False)
        threshold = (MAX_ANIM_SIZE_BYTES * SKIP_MULTIPLIER_ANIM) if animated else (MAX_STATIC_SIZE_BYTES * SKIP_MULTIPLIER_STATIC)

        if estimated_size > threshold:
            print(f"Skipping {f}: estimated {estimated_size/1024:.0f}KB too large")
            continue

        (animated_files if animated else static_files).append(f)

    except Exception as e:
        print(f"Error opening {f}: {e}")

print(f"Selected {len(static_files)} static and {len(animated_files)} animated stickers.")

def process_sticker_list(sticker_list, pack_type):
    if len(sticker_list) < 3:
        print(f"Skipping {pack_type}: not enough stickers")
        return []

    packs_json = []
    used_names = set()

    for pack_num in range(math.ceil(len(sticker_list) / stickers_per_pack)):
        pack_folder = os.path.join(output_folder, f"{pack_type}_{pack_num+1}")
        os.makedirs(pack_folder, exist_ok=True)

        stickers_json = []
        pack_stickers = sticker_list[pack_num*stickers_per_pack:(pack_num+1)*stickers_per_pack]

        for idx, f in enumerate(pack_stickers, 1):
            input_path = os.path.join(input_folder, f)
            safe_name = sanitize_filename(f, used_names)
            output_path = os.path.join(pack_folder, safe_name)

            print(f"{pack_type} pack {pack_num+1}, {idx}/{len(pack_stickers)}: {f}")

            try:
                im = Image.open(input_path)

                if getattr(im, "is_animated", False):
                    frames = []
                    duration = im.info.get("duration", 100)
                    for frame in range(im.n_frames):
                        im.seek(frame)
                        frames.append(add_white_stroke(resize_and_pad(im.convert("RGBA"))))
                    if not save_animated_webp(frames, output_path, duration):
                        continue
                else:
                    im_rgba = im.convert("RGBA")
                    im_stroked = add_white_stroke(resize_and_pad(im_rgba))
                    save_static_webp(im_stroked, output_path)

                stickers_json.append({
                    "image_file": safe_name,
                    "emojis": emoji_for_all,
                    "accessibility_text": os.path.splitext(safe_name)[0]
                })

            except Exception as e:
                print(f"Error: {f} → {e}")

        # Tray
        first = stickers_json[0]["image_file"]
        tray_name = f"{pack_type}_{pack_num+1}_tray.webp"
        create_tray_image(os.path.join(pack_folder, first), os.path.join(pack_folder, tray_name))

        packs_json.append({
            "identifier": f"{pack_type}_{pack_num+1}",
            "name": f"{pack_name} {pack_type.capitalize()} {pack_num+1}",
            "publisher": author_name,
            "tray_image_file": tray_name,
            "image_data_version": "1",
            "avoid_cache": False,
            "publisher_email": "",
            "publisher_website": "",
            "privacy_policy_website": "",
            "license_agreement_website": "",
            "animated_sticker_pack": pack_type == "animated",
            "stickers": stickers_json
        })

    return packs_json

all_packs = []
print("Processing Animated webps... This will take a long time.")
all_packs += process_sticker_list(animated_files, "animated")
print("Processing Static files...")
all_packs += process_sticker_list(static_files, "static")

with open(os.path.join(output_folder, "contents.json"), "w", encoding="utf-8") as f:
    json.dump({
        "android_play_store_link": "",
        "ios_app_store_link": "",
        "sticker_packs": all_packs
    }, f, indent=2, ensure_ascii=False)

print("\n✅ Done!")