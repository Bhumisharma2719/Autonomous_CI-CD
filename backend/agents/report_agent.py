def generate_report(error, fix):

    report = f"""
    ERROR DETECTED:
    {error}

    AI FIX:
    {fix}
    """

    with open("report.txt", "w") as f:
        f.write(report)

    print("Report generated.")