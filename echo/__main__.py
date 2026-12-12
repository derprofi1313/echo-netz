import sys


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "collect":
        from echo.collect import run
        run()
    elif cmd == "doctor":
        from echo.doctor import run
        sys.exit(run())
    elif cmd == "status":
        from echo.status import run
        run()
    else:
        print("Befehle: collect | doctor | status | update")
        sys.exit(2)


main()
