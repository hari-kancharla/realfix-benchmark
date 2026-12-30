from packaging.direct_url import DirectUrl, VcsInfo


def test_password_containing_at_sign():
    url = DirectUrl(
        url="https://user:pa@ss@g.c/user/repo.git",
        vcs_info=VcsInfo(vcs="git", commit_id="a" * 40),
    )
    assert url.to_dict()["url"] == "https://g.c/user/repo.git"
