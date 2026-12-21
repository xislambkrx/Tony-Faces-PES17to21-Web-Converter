import sys

if __name__=="__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--worker":
        from faceapp.worker import execute
        raise SystemExit(execute(sys.argv[2]))
    from faceapp.ui import main
    raise SystemExit(main())

