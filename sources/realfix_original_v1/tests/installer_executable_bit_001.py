from unittest import mock

from installer import install


class Source:
    distribution = "fancy"
    version = "1.0.0"
    dist_info_dir = "fancy-1.0.0.dist-info"
    data_dir = "fancy-1.0.0.data"
    dist_info_filenames = ["WHEEL"]

    def read_dist_info(self, filename):
        return "Wheel-Version: 1.0\nRoot-Is-Purelib: true\n"

    def get_contents(self):
        import io

        yield ("fancy/__init__.py", "", ""), io.BytesIO(b""), True


def test_additional_metadata_is_not_executable():
    destination = mock.MagicMock()
    install(source=Source(), destination=destination, additional_metadata={"fun": b"x"})
    flags = [
        call.kwargs["is_executable"]
        for call in destination.write_file.call_args_list
        if call.kwargs["path"].endswith("fun")
    ]
    assert flags == [False]
