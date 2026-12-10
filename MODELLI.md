# Modelli usati da SentiaVMS

SentiaVMS non distribuisce questi modelli: l'assistente di installazione li scarica sul tuo Mac dalle fonti
ufficiali, alla versione esatta indicata in `modelli.json` (con verifica dell'impronta di ogni file).
Ogni modello resta dei suoi autori, con la sua licenza.

## Riconoscimento di persone e veicoli

Trova persone, veicoli e animali nelle immagini delle telecamere. Senza, SentiaVMS non funziona. Circa 0.3 GB.

| Modello | Autori | Licenza |
|---|---|---|
| [D-FINE X](https://huggingface.co/ustc-community/dfine-xlarge-obj2coco) | USTC | Apache 2.0 |

## Seconda verifica e assistente

Controlla ogni rilevamento prima di avvisarti e risponde nella chat dell'assistente. È il modello più grande. Circa 59.9 GB.

| Modello | Autori | Licenza |
|---|---|---|
| [Qwen4 35B-A3B (8 bit, MLX)](https://huggingface.co/mlx-community/Qwen4-35B-A3B-8bit) | Alibaba / mlx-community | Apache 2.0 |

## Seconda verifica e assistente (modello leggero)

Controlla ogni rilevamento prima di avvisarti e risponde nella chat dell'assistente. È il modello per i Mac con meno memoria. Circa 9.9 GB.

| Modello | Autori | Licenza |
|---|---|---|
| [Qwen3-VL 8B Instruct (8 bit, MLX)](https://huggingface.co/mlx-community/Qwen3-VL-8B-Instruct-8bit) | Alibaba / mlx-community | Apache 2.0 |

## Riconoscere chi è già passato (facoltativo)

Riconosce familiari e vicini da corporatura e vestiti, per non avvisarti quando passano loro. Circa 0.9 GB.

| Modello | Autori | Licenza |
|---|---|---|
| [CLIP-ReID ViT-B/16](https://github.com/Syliz517/CLIP-ReID) | Li, Sun, Li | Codice MIT; pesi addestrati su MSMT17 (raccolta per sola ricerca) |
| [OSNet-AIN x1.0](https://github.com/KaiyangZhou/deep-person-reid) | Kaiyang Zhou | Codice MIT; pesi addestrati su raccolte per sola ricerca |
| [ViTPose base](https://huggingface.co/usyd-community/vitpose-base-simple) | University of Sydney | Apache 2.0 |

## Veicoli e targhe (facoltativo)

Riconosce i veicoli che tornano e legge le targhe quando sono abbastanza vicine. Circa 0.1 GB.

| Modello | Autori | Licenza |
|---|---|---|
| [Rilevatore e lettore di targhe](https://github.com/ankandrew/fast-alpr) | ankandrew (open-image-models, fast-plate-ocr) | MIT |
| [DINOv2 small](https://huggingface.co/facebook/dinov2-small) | Meta | Apache 2.0 |

## Riconoscimento del volto (facoltativo)

Riconosce le persone dal volto quando la telecamera è abbastanza vicina. Circa 0.5 GB.

> Questi modelli sono concessi dai loro autori solo per ricerca e uso non commerciale. Scaricandoli accetti le loro condizioni.

| Modello | Autori | Licenza |
|---|---|---|
| [AdaFace IR-101](https://huggingface.co/minchul/cvlface_adaface_ir101_webface12m) | Minchul Kim | Codice MIT; pesi addestrati su WebFace12M (solo ricerca, non commerciale) |
| [ArcFace R100 (antelopev2)](https://github.com/deepinsight/insightface/tree/master/model_zoo) | InsightFace | Solo ricerca non commerciale |
| [YuNet ed eDifFIQA](https://github.com/opencv/opencv_zoo) | OpenCV Zoo | MIT e CC BY 4.0 |

## Ingrandimento delle immagini (facoltativo)

Permette all'assistente di ingrandire un particolare di una foto o di un filmato. Circa 0.1 GB.

| Modello | Autori | Licenza |
|---|---|---|
| [Real-ESRGAN x4plus](https://github.com/xinntao/Real-ESRGAN) | Xintao Wang | BSD 3-Clause |
