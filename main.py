if __name__ == "__main__":
    import sys
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        from pavimenta.selftest import run
        run(sys.argv[2])
    else:
        from pavimenta.ui import main
        main()
