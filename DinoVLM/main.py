from pathlib import Path
import csv
import torch
from PIL import Image, ImageDraw
from transformers import AutoProcessor, AutoModelForZeroShotObjectDetection
import os
import json
import base64
from openai import OpenAI
from io import BytesIO
from ultralytics import YOLO

client = OpenAI()


warning_model = YOLO(
    Path(__file__).resolve().parent / "models" / "best.pt"
)

# ---------- Settings ----------
MODEL_ID = "IDEA-Research/grounding-dino-tiny"   # or "grounding-dino-base" (more accurate, slower)
IMAGE_DIR = Path("images")
OUTPUT_DIR = Path("results_dino")
PROMPT = "a ladder."          # lowercase, must end with a period
BOX_THRESHOLD = 0.25          # box confidence; lower = more detections
TEXT_THRESHOLD = 0.25         # how well the box matches the text
EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def crop_ladder(image, box, padding=0.08):

    x1, y1, x2, y2 = [int(v) for v in box]

    width = x2 - x1
    height = y2 - y1

    pad_x = int(width * padding)
    pad_y = int(height * padding)

    x1 = max(0, x1 - pad_x)
    y1 = max(0, y1 - pad_y)
    x2 = min(image.width, x2 + pad_x)
    y2 = min(image.height, y2 + pad_y)

    return image.crop((x1, y1, x2, y2))

def check_warning_label(ladder_crop):

    results = warning_model.predict(
        source=ladder_crop,
        conf=0.05,
        verbose=False
    )

    boxes = results[0].boxes

    if boxes is None or len(boxes) == 0:
        return "NOT_DETECTED", 0.0

    confidence = float(boxes.conf.max().item())

    if confidence >= 0.60:
        return "DETECTED", confidence

    return "UNCERTAIN", confidence

INSPECTION_PROMPT = """
You are an assistant performing a visual ladder safety inspection
according to the organization's ladder inspection checklist.

Your task is to classify the ladder and inspect its visible components.
The other model sees stair as ladder so if its anything else from a ladder ignore it.

IMPORTANT GENERAL RULES:

1. Only report what is actually visible in the photograph.
2. Never assume that an invisible component is intact.
3. Never report a defect simply because something is not visible.
4. If a component cannot be assessed, use UNCLEAR.
5. If a closer picture or another camera angle is needed,
   explain exactly what picture is required.
6. Do not invent defects or missing components.
7. Do not assess mechanical functions.
8. Do not make a final safety certification.
9. Assess each applicable checklist item individually.
10. Do not omit any applicable checklist item.

FINDING VALUES:

OK:
No visible defect identified and the relevant component
is sufficiently visible.

DEFECT:
A defect is clearly visible.

UNCLEAR:
The component cannot be assessed reliably from this image.

NOT_APPLICABLE:
The checklist explicitly excludes this item for this ladder.

Do not use OK simply because you cannot see a defect.

CONFIDENCE:
Provide a confidence value between 0.0 and 1.0.
This represents your visual confidence in the finding,
not a statistically calibrated probability.


==================================================
SECTION 1: LADDER CLASSIFICATION
==================================================

First identify the ladder.

1. ladder_type:
   LEANING_LADDER
   STEPLADDER
   PLATFORM_LADDER
   MULTIPURPOSE_LADDER
   EXTENSION_LADDER
   STEP_STOOL
   OTHER
   UNCLEAR

2. material:
   ALUMINIUM
   WOOD
   STEEL
   PLASTIC
   STAINLESS_STEEL
   OTHER
   UNCLEAR

3. tread_type:
   STEPS
   RUNGS
   UNCLEAR

4. has_wheels:
   true, false or null if uncertain.

5. has_accessories:
   true, false or null if uncertain.

For each classification provide a confidence value.

Do not guess the ladder type or material if the image
does not provide sufficient evidence.


==================================================
SECTION 2: RAILS
==================================================

Inspect the ladder rails.

RAILS_DEFORMATION (Phase 1):
Are the rails visibly bent or deformed?

RAILS_DAMAGE (Phase 1):
Are there visible cracks, breaks or other structural damage?

RAILS_SHARP_EDGES (Phase 2):
Are there visible sharp edges, splinters or burrs?

RAILS_WEAR (Phase 2):
Is there visible wear on the rails?

RAILS_WOOD_PROTECTION (Phase 2):
Is the protective coating missing or damaged?
Only applicable to wooden ladders.

RAILS_NO_PATCH (Phase 1):
Are the rails visibly repaired, patched or welded?
A visible repair or weld is a DEFECT.


==================================================
SECTION 3: STEPS AND RUNGS
==================================================

Inspect all visible steps or rungs.

The checklist uses the term RUNGS for these inspection
items, but they also apply to ladder steps.

RUNGS_DEFORMATION (Phase 1):
Are any steps or rungs visibly bent or deformed?

RUNGS_DAMAGE (Phase 1):
Are any steps or rungs damaged, broken or missing?

RUNGS_SHARP_EDGES (Phase 2):
Are there visible sharp edges on the steps or rungs?

RUNGS_RAIL_JOINT (Phase 1):
Are the connections between the steps/rungs and rails
visibly loose or broken?

RUNGS_WEAR (Phase 2):
Are the anti-slip grooves visibly worn?


==================================================
SECTION 4: SPREADER
==================================================

Inspect the spreader belt or chain.

SPREADER_COMPLETE (Phase 1):
Is the spreader missing or visibly hanging loose?

SPREADER_DAMAGE (Phase 1):
Is the spreader visibly torn or frayed?

These checks only apply to:
- STEPLADDER
- PLATFORM_LADDER
- MULTIPURPOSE_LADDER

For other ladder types, mark NOT_APPLICABLE.


==================================================
SECTION 5: FITTINGS
==================================================

Inspect the visible joints, hinges, screws, rivets
and other fittings.

FITTINGS_DAMAGE_CORROSION (Phase 1):
Are the fittings visibly damaged or rusty?

FITTINGS_COMPLETE (Phase 1):
Are screws, rivets or other fittings visibly missing?

FITTINGS_WEAR (Phase 2):
Are the fittings visibly worn?

These checks apply to all ladders except
one-piece LEANING_LADDER types.


==================================================
SECTION 6: FEET
==================================================

Inspect the ladder feet and foot caps.

FEET_COMPLETE (Phase 1):
Are any foot caps visibly missing?

FEET_WEAR_DAMAGE (Phase 2):
Are the feet visibly worn or damaged?

Do not assume all feet are present if they cannot
be seen in the photograph.


==================================================
SECTION 7: ACCESSORIES AND MARKINGS
==================================================

ACCESSORIES_COMPLETE (Phase 2):
Are accessories, such as stabilizer bars or hooks,
visibly missing or loose?

Only applicable when the ladder has accessories.

MARKING_INSTRUCTIONS (Phase 2):
Is the instruction pictogram or information sticker
present on the ladder?

NO_CONTAMINATION (Phase 2):
Is there visible oil, paint or dirt on the rails
or steps/rungs?

For contamination, finding DEFECT means contamination
is visible. Finding OK means no visible contamination
was identified on the sufficiently visible surfaces.


==================================================
SECTION 8: DO NOT INSPECT
==================================================

Do not assess the following:

- SPREADER_FUNCTION: Mechanical function of the spreader.
- FITTINGS_FUNCTION: Mechanical function of fittings.
- FITTINGS_LUBRICATION: Lubrication.
- WHEEL_FUNCTION: Mechanical function of wheels.

These remain open for human inspection.

The following are handled by other systems:

- Identification plate (Z3): Plate reader.
- Ladder angle (S1): Geometry system.
- Pallet/position (S2): Geometry system.

Do not include these in the visual inspection results.


==================================================
SECTION 9: OUTPUT FORMAT
==================================================

Return valid JSON only.

Use exactly this structure:

{
    "classification": {
        "ladder_type": {
            "value": "STEPLADDER",
            "confidence": 0.95
        },
        "material": {
            "value": "ALUMINIUM",
            "confidence": 0.90
        },
        "tread_type": {
            "value": "STEPS",
            "confidence": 0.95
        },
        "has_wheels": {
            "value": false,
            "confidence": 0.95
        },
        "has_accessories": {
            "value": true,
            "confidence": 0.90
        }
    },
    "items": [
        {
            "id": "RAILS_DEFORMATION",
            "phase": 1,
            "finding": "OK",
            "confidence": 0.90,
            "photo": "current_image",
            "remark": "",
            "requested_view": null
        }
    ]
}

Include every checklist ID listed above exactly once.

Use the correct phase number for every item.

For each item:
- finding must be OK, DEFECT, UNCLEAR or NOT_APPLICABLE.
- confidence must be a number between 0.0 and 1.0.
- photo must identify the image used.
- remark must explain a defect or uncertainty.
- requested_view must be null if no additional image is
  required, otherwise describe the requested image.

If a defect is found, explain its visible location.
If an item is UNCLEAR, explain what is missing from
the image and what additional view would help.

Do not return Markdown, explanations or text outside JSON.
"""

def analyze_ladder(cropped_image):

    # Convert the PIL image to base64
    buffer = BytesIO()
    cropped_image.save(buffer, format="JPEG")

    image_base64 = base64.b64encode(
        buffer.getvalue()
    ).decode("utf-8")

    response = client.responses.create(
        model="gpt-4.1",
        input=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": INSPECTION_PROMPT
                    },
                    {
                        "type": "input_image",
                        "image_url": f"data:image/jpeg;base64,{image_base64}",
                        "detail": "high"
                    }
                ]
            }
        ],
        text={
            "format": {
                "type": "json_object"
            }
        }
    )

    # Convert the JSON string into a Python dictionary
    result = json.loads(response.output_text)

    return result

# ---------- Load model ----------
device = "cuda" if torch.cuda.is_available() else "cpu"
processor = AutoProcessor.from_pretrained(MODEL_ID)
model = AutoModelForZeroShotObjectDetection.from_pretrained(MODEL_ID).to(device)
print(f"Model loaded on {device}")

OUTPUT_DIR.mkdir(exist_ok=True)
images = sorted(p for p in IMAGE_DIR.iterdir() if p.suffix.lower() in EXTENSIONS)
rows = []



# ---------- Detect and inspect ALL ladders in ALL images ----------

total_images = 0
total_ladders = 0

for img_path in images:

    print(f"\n========== Processing {img_path.name} ==========")

    total_images += 1

    # Load image
    image = Image.open(img_path).convert("RGB")
    original_image = image.copy()

    # Run Grounding DINO
    inputs = processor(
        images=original_image,
        text=PROMPT,
        return_tensors="pt"
    ).to(device)

    with torch.no_grad():
        outputs = model(**inputs)

    results = processor.post_process_grounded_object_detection(
        outputs,
        inputs.input_ids,
        threshold=BOX_THRESHOLD,
        text_threshold=TEXT_THRESHOLD,
        target_sizes=[original_image.size[::-1]],
    )[0]

    # Check whether ladders were detected
    number_of_ladders = len(results["boxes"])

    if number_of_ladders == 0:
        print("No ladder found.")
        continue

    print(f"Found {number_of_ladders} ladder(s).")

    # Process EVERY detected ladder in this image
    for i, (box, score) in enumerate(
        zip(results["boxes"], results["scores"]), start=1
    ):

        total_ladders += 1

        x1, y1, x2, y2 = [round(v) for v in box.tolist()]

        print(f"\n--- Ladder {i} ---")
        print(f"Confidence: {score:.2f}")
        print(f"Bounding box: {x1}, {y1}, {x2}, {y2}")

        # 1. Crop ladder
        cropped_ladder = crop_ladder(original_image, box)

        # Create a unique name for this ladder
        ladder_name = f"{img_path.stem}_ladder_{i}"

        crop_path = OUTPUT_DIR / f"{ladder_name}_crop.jpg"
        cropped_ladder.save(crop_path)

        print(f"Crop saved: {crop_path}")

       
        # 2. Check the cropped ladder with YOLO
        print("\nChecking for warning label with YOLO...")

        label_status, label_confidence = check_warning_label(cropped_ladder)

        print(f"Warning label: {label_status}")
        print(f"Label confidence: {label_confidence:.2f}")

        # Prepare the common result information
        result_data = {
            "image": img_path.name,
            "ladder": i,
            "detection_confidence": float(score),
            "warning_label": {
                "detected": label_status == "DETECTED",
                "status": label_status,
                "confidence": label_confidence
            },
            "inspection": None
        }

        # 3. Decide what happens next

        
        # 3. Decide what happens next

        if label_status == "DETECTED":

            print("WARNING LABEL FOUND!")
            print("Skipping OpenAI inspection.")

            result_data["status"] = "ALREADY_CHECKED"
            result_data["safety_status"] = "NOT_TO_USE"

            status = "ALREADY_CHECKED"

        else:

            # Both NOT_DETECTED and UNCERTAIN continue to OpenAI

            if label_status == "UNCERTAIN":
                print("WARNING LABEL UNCERTAIN!")
                print("Continuing inspection, but human review is required.")

                result_data["human_review_required"] = True

            else:
                print("No warning label detected.")

                result_data["human_review_required"] = False

            print("Starting OpenAI ladder inspection...")

            try:

                inspection_result = analyze_ladder(cropped_ladder)

                print("\nOPENAI RESPONSE RECEIVED!")
                print(json.dumps(inspection_result, indent=4))

                result_data["inspection"] = inspection_result

                result_data["status"] = "INSPECTION_COMPLETED"
                result_data["safety_status"] = "REQUIRES_CHECKLIST_REVIEW"

                status = "INSPECTION_COMPLETED"

            except Exception as e:

                import traceback

                print("\nOPENAI ERROR:")
                traceback.print_exc()

                result_data["status"] = "API_ERROR"
                result_data["safety_status"] = "UNKNOWN"

                status = "API_ERROR"

        # Save JSON result for every ladder
        json_path = OUTPUT_DIR / f"{ladder_name}_inspection.json"

        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(
                result_data,
                f,
                indent=4,
                ensure_ascii=False
            )

        print(f"Result saved: {json_path}")

        # Add detection to CSV data
        rows.append([
            img_path.name,
            i,
            float(score),
            [x1, y1, x2, y2],
            status
        ])


        # Save the JSON result for every ladder
        json_path = OUTPUT_DIR / f"{ladder_name}_inspection.json"

        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(
                result_data,
                f,
                indent=4,
                ensure_ascii=False
            )

        print(f"Result saved: {json_path}")

        # Add detection to CSV data
        rows.append([
            img_path.name,
            i,
            float(score),
            [x1, y1, x2, y2],
            status
        ])




# ---------- Save CSV ----------

with open(OUTPUT_DIR / "detections.csv", "w", newline="", encoding="utf-8") as f:

    w = csv.writer(f)

    w.writerow([
        "image",
        "ladder_number",
        "confidence",
        "box_xyxy",
        "status"
    ])

    w.writerows(rows)


print("\n========== FINISHED ==========")
print(f"Images processed: {total_images}")
print(f"Ladders detected: {total_ladders}")
print(f"Results saved in: {OUTPUT_DIR}/")
