import sys


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "collect":
        from echo.collect import run
        run()
    elif cmd == "gpu":
        from echo.gpu import run
        run()
    elif cmd == "pause":
        from echo.gpu import pause
        pause(sys.argv[2] if len(sys.argv) > 2 else "2h")
    elif cmd == "labels":
        from echo.labels import update_all
        print(update_all(), "Streams")
    elif cmd == "doctor":
        from echo.doctor import run
        sys.exit(run())
    elif cmd == "status":
        from echo.status import run
        run()
    else:
        print("Befehle: live | watch | status | doctor | pause 2h | pause aus | collect | gpu | update")
        sys.exit(2)


main()
