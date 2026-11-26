import argparse
from getpass import getpass

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Account, engine, init_db
from .routes import EMAIL_PATTERN
from .security import passwords


def main() -> None:
    parser = argparse.ArgumentParser(description="Set up SAE Classroom.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db", help="Create the FastAPI classroom tables.")
    teacher = commands.add_parser("create-teacher", help="Create a teacher account.")
    teacher.add_argument("--name", required=True)
    teacher.add_argument("--email", required=True)
    commands.add_parser("prepare-model", help="Download and test the semantic model cache.")
    arguments = parser.parse_args()

    if arguments.command == "prepare-model":
        from .semantic import suggest_grades

        question = {"reference": "Water turns into a gas when it evaporates.", "marks": 5}
        answer = "Evaporation changes water from liquid to vapour."
        sample = suggest_grades([question], {"0": answer})["0"]
        if sample["score"] is None:
            parser.exit(1, "The model did not return a mark for its sample answer.\n")
        print(f"The semantic model is ready. Sample suggested mark: {sample['score']}/5.")
    elif arguments.command == "init-db":
        init_db()
        print("Classroom tables are ready.")
    else:
        name, email = arguments.name.strip(), arguments.email.strip().lower()
        if not 1 <= len(name) <= 100 or len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
            parser.error("Enter a name and valid email address.")
        with Session(engine()) as database:
            if database.scalar(select(Account.id).where(Account.email == email)):
                parser.error("This email is already registered.")
            password = getpass("Teacher password (at least 10 characters): ")
            if not 10 <= len(password) <= 128 or password != getpass("Confirm teacher password: "):
                parser.error("Passwords must match and be 10 to 128 characters.")
            database.add(Account(name=name, email=email, password_hash=passwords.hash(password), role="teacher"))
            database.commit()
        print("Teacher account created.")


if __name__ == "__main__":
    main()
