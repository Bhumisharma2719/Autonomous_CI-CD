from git import Repo
import datetime


def commit_and_push(repo_path):

    repo = Repo(repo_path)

    # create unique branch name
    branch_name = "ai-fix-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")

    print(f"🌿 Creating new branch: {branch_name}")

    # create and checkout new branch
    repo.git.checkout("-b", branch_name)

    # add all changes
    repo.git.add(A=True)

    # commit
    repo.index.commit("🤖 AI Auto Fix Applied")

    # push branch
    origin = repo.remote(name="origin")
    origin.push(branch_name)

    print(f"🚀 Changes pushed to branch: {branch_name}")