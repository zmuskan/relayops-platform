def test_package_exposes_version() -> None:
    import relayops

    assert relayops.__version__ == "0.1.0"
