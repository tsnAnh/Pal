"""pm.filesystem.inherit_parent_acl on real Windows ACLs (the publication-level case is in test_worker_publication)."""


from pm.filesystem import inherit_parent_acl


def test_never_raises(tmp_path):
    assert inherit_parent_acl(tmp_path / "missing") is False
