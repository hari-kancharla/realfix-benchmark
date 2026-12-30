import pytest

import idna


def test_label_from_upstream_report():
    with pytest.raises(idna.IDNAError):
        idna.decode(b'xn--ukba655qaaaa14431eeaaba.c')
