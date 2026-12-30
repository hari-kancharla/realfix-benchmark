import pytest
from click.testing import CliRunner

import click


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [({}, {"default": True}, "green"), ({"default": True}, {}, "red")],
)
def test_shared_name_uses_the_declared_default(first, second, expected):
    @click.command()
    @click.option("--red", "color", flag_value="red", **first)
    @click.option("--green", "color", flag_value="green", **second)
    def command(color):
        click.echo(color)

    assert CliRunner().invoke(command, []).output.strip() == expected
