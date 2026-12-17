from app.cli import main


def test_guide_default_and_subcommand(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "3 分钟上手" in out
    assert "make first" in out

    assert main(["guide"]) == 0
    assert "virtual-ip" in capsys.readouterr().out
