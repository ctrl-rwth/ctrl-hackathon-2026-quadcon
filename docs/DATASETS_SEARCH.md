# Public ladder data: what exists

About 20 minutes of web search on 28 Nov 2026 (the "Checked" date of every row). Nothing was
downloaded except class-list text files; CSV sizes come from HTTP headers.

## Summary: what we can realistically use before Sunday 12:00

1. Keep `yolov8m-oiv7.pt`. Open Images "Ladder" has boxes only; it is not one of the 350 mask classes.
2. Extra ladder boxes: Open Images validation + test box CSVs (about 102 MB together) filtered by `/m/012w5l`, or FiftyOne with `classes=["Ladder"]`. The train CSV is 2.26 GB.
3. Ladder masks: LVIS has `ladder` and `stepladder`; one Roboflow set (ESCO) reportedly has ladder masks.
4. No public dataset labelled with ladder defects (bent rail, missing rung, foot cap, rust, sticker) was found. Closest: small, undocumented Roboflow sets with state labels.
5. Roboflow Universe blocked our fetches (HTTP 403), so section 2 is unconfirmed. Defect checks rest on our own frames, nesseler's 14 photos, the VLM and geometry.

## 1. Open Images V7, class "Ladder"

| Source | Link | What it has | Licence (as stated) | Checked |
|---|---|---|---|---|
| Facts page | https://storage.googleapis.com/openimages/web/factsfigures_v7.html | Whole dataset: train 1,743,042 images / 14,610,229 boxes; validation 41,620 / 303,980; test 125,436 / 937,327. Ladder alone: **not found**. | "The annotations are licensed by Google LLC under CC BY 4.0 license. The images are listed as having a CC BY 2.0 license." Verify each image yourself, Google says. | opened |
| Class lists | https://storage.googleapis.com/openimages/v7/oidv7-class-descriptions-boxable.csv, https://storage.googleapis.com/openimages/v7/oidv7-classes-segmentation.txt | Ladder is `/m/012w5l`. It is not among the 350 MIDs of the segmentation list: **no masks**. | as above | opened |
| Download page | https://storage.googleapis.com/openimages/web/download_v7.html | Recommends FiftyOne for class subsets, or `downloader.py` with image IDs filtered from the box CSVs. CSV bytes: train 2,258,447,590; validation 25,105,048; test 77,484,237. | not stated | opened |
| FiftyOne zoo | https://docs.voxel51.com/dataset_zoo/datasets/open_images_v7.html | `open-images-v7` with `classes=[...]`, `label_types=["detections"]`. "Only the required images will be downloaded". Its source points at the same three CSVs. | "Dataset license: CC-BY-2.0" | opened |

## 2. Roboflow Universe (search-engine snippets only)

| Source | Link | What it has | Licence (as stated) | Checked |
|---|---|---|---|---|
| Ladder-safety (AI Sense Ltd) | https://universe.roboflow.com/ai-sense-ltd/ladder-safety-v4xbj | 223 images, boxes, `ladder_safe` / `ladder_unsafe`. **State labels**, undocumented. | "CC BY 4.0" (snippet) | 403 |
| "07" | https://universe.roboflow.com/01-q2jzg/07-e95e5 | `ladder`, `fully_locked`, `not_fully_locked`, `outrigger`, `rung`. **State labels**. Image count not found. | not stated | not opened |
| ladders Detection (IVETM) | https://universe.roboflow.com/ivetm/ladders-detection | 173 images, boxes, one class `Non-compliance-ladders`. | "CC BY 4.0" (snippet) | not opened |
| People and Ladders | https://universe.roboflow.com/roboflow-universe-projects/people-and-ladders | 974 images, boxes, Ladder and Person. | not stated | 403 |
| construction-safety (ESCO) | https://universe.roboflow.com/esco-7veqt/construction-safety-azgqb | 4504 images, instance segmentation: worker, roof, ladder, scaffold. | "CC BY 4.0" (snippet) | not opened |

API key: the roboflow-python README (https://github.com/roboflow/roboflow-python, opened) says "you first need to authenticate with your Roboflow account". Whether the website ZIP downloads without an account: not confirmed.

## 3. Ladder defects or ladder-safety labels

**No dataset with defect labels found.** Nearest:

| Source | Link | What it has | Licence (as stated) | Checked |
|---|---|---|---|---|
| CERTH, "Ladder Walking Detection via Action Recognition" (2025) | https://zenodo.org/records/16991128 | Paper PDF only; the YouTube-derived dataset is not attached. Action labels. | "Creative Commons Attribution 4.0 International" (record) | opened |
| ICCEPM 2024 ladder-activity paper | https://koreascience.kr/article/CFKO202431947119572.pdf | Snippet: YOLOv5, worker on ladder, co-worker. No data link seen. | not stated | PDF unreadable |

Queries: `ladder defect detection dataset damaged ladder inspection images`; `"ladder" dataset broken rung OR "missing rung" OR "bent rail" OR "ladder inspection" kaggle OR zenodo OR "mendeley data" OR huggingface`; `stepladder safety computer vision dataset worker on ladder unsafe use`; `ladder safety dataset github OR arxiv outrigger A-type ladder AI Hub`; `roboflow universe ladder "fully_locked" "not_fully_locked"`.

## 4. Other datasets with a ladder class

| Source | Link | What it has | Licence (as stated) | Checked |
|---|---|---|---|---|
| LVIS v1 | https://raw.githubusercontent.com/facebookresearch/detectron2/main/detectron2/data/datasets/lvis_v1_categories.py | `ladder` (id 621, frequency `f`), `stepladder` (id 1012, frequency `r`). Masks. | not confirmed | opened |
| Objects365 | https://www.objects365.org/download.html | `Ladder` (index 172 in Ultralytics `Objects365.yaml`). Boxes. Registration required. | Annotations "are licensed under a Creative Commons Attribution 4.0 License."; "Use of images must abide by the Flickr Terms of Use." | opened |
| ADE20K, 150 classes | https://raw.githubusercontent.com/CSAILVision/sceneparsing/master/objectInfo150.csv | **No ladder** (only stairs, stairway, escalator, step). | Terms page did not load | opened |
| COCO-Stuff | https://raw.githubusercontent.com/nightrome/cocostuff/master/labels.txt | **No ladder** (only `stairs`). | "COCO-Stuff annotations & code: Creative Commons Attribution 4.0 License"; "COCO images: Flickr Terms of use" | opened |

## Not verified

- Every Roboflow row (counts, classes, licences).
- Ladder image or box count in Open Images: no published figure.
- LVIS licence: `lvisdataset.org/dataset` returned 404. Masks on COCO images and `f` / `r` = frequent / rare are from memory.
- ADE20K full index (3,688 categories, registration needed): "ladder" not checked; `ade20k.csail.mit.edu` refused the connection.
- FiftyOne fetching the whole 2.26 GB train CSV for one class: inferred from source, not run.
