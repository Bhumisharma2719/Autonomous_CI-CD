import os
from git import Repo, GitCommandError
from dotenv import load_dotenv

load_dotenv()  # loads .magesenv if present


def clone_or_pull_repo(repo_url):

    repo_name = repo_url.split("/")[-1].replace(".git", "")
    base_dir = "repo"

    # Ensure repo folder exists
    if not os.path.exists(base_dir):
        os.makedirs(base_dir)

    local_path = os.path.join(base_dir, repo_name)

    token = os.getenv("GITHUB_TOKEN")

    # 🔹 If repo already exists → pull latest changes
    if os.path.exists(local_path):
        try:
            print("Repository already exists. Pulling latest changes...")
            repo = Repo(local_path)
            repo.git.pull("origin", "main")
            return local_path
        except Exception as e:
            raise Exception(f"Error pulling existing repo: {e}")

    # 🔹 Try cloning normally (public repo case)
    try:
        print("Cloning repository...")
        Repo.clone_from(repo_url, local_path)
        return local_path

    except GitCommandError:

        # 🔹 If private repo → retry with token
        if token:
            try:
                print("Private repository detected. Retrying with authentication...")

                auth_url = repo_url.replace(
                    "https://",
                    f"https://{token}@"
                )

                Repo.clone_from(auth_url, local_path)
                return local_path

            except GitCommandError as e:
                raise Exception("Authentication failed. Check your GITHUB_TOKEN.") from e

        else:
            raise Exception(
                "Private repository detected. Please set GITHUB_TOKEN environment variable."
            )