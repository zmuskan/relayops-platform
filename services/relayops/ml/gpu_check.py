"""Print whether PyTorch can use the GPU (python tasks.py gpu-check)."""

from relayops.ml import configure_environment


def main() -> int:
    configure_environment()
    import torch

    print(f"torch {torch.__version__}")
    if not torch.cuda.is_available():
        print("CUDA not available - training M4 needs --allow-cpu")
        return 1
    props = torch.cuda.get_device_properties(0)
    print(f"GPU {props.name}, {props.total_memory / 2**30:.1f} GiB, CUDA {torch.version.cuda}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
