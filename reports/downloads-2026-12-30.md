# Model and dataset downloads, 2026-12-30

Fresh downloads, checked against the revisions pinned in the code. "Match" for models means the file's SHA-256 equals the one Hugging Face records for that revision; for datasets, the one pinned in `services/relayops/data/`.

| Artifact | Revision | SHA-256 | Match |
|---|---|---|---|
| sentence-transformers/all-MiniLM-L6-v2 `model.safetensors` | `1110a243` | `53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db` | yes |
| BAAI/bge-small-en-v1.5 `model.safetensors` | `5c38ec7c` | `3c9f31665447c8911517620762200d2245a2518d6e7208acc78cd9db317e21ad` | yes |
| cross-encoder/ms-marco-MiniLM-L6-v2 `model.safetensors` | `233902d2` | `821d1aa69520101d6e0737f78a042ae25b19e5cb9160701909d10434f4aeb0ae` | yes |
| BANKING77 `train.parquet` (10,003 rows) | `18469841` | `8dc89b87a188509c42cce5a086e8f7c1ff4a225bdd9ae3f23e6cdfa5806e363a` | yes |
| BANKING77 `test.parquet` (3,080 rows) | `18469841` | `1f40f777c33f0edfa6c530ff84fe2878db6490838c12d22d036f626948905341` | yes |
| CLINC150 `train.parquet` | `155b9c71` | `30188119cf9f86fc9db27e1c22442d091cb5cb0913c9496f945fe11e7a02a28f` | yes |
| CLINC150 `validation.parquet` | `155b9c71` | `fbd545b46c611c4a7ba4b48cae6c7f09bb5b59f33ff56206ad1cd366c85cdfaa` | yes |
| CLINC150 `test.parquet` | `155b9c71` | `3e60e45b25bf86543aa5df8ba4fcc674114164e6184f0197690648c2908d0102` | yes |

The dataset validation (77 labels, duplicate counts) equals `reports/phase2/banking77_validation.md`.

Needs four hosts: `huggingface.co`, `us.aws.cdn.hf.co`, `download.pytorch.org`, `download-r2.pytorch.org`, and `HF_HUB_DISABLE_XET=1` where other Hugging Face hosts are blocked.
