import os

import pytest

from shipvoice.anysfu.transports.cloudflare.packet import Packet, decode, encode


@pytest.mark.parametrize(
    "seq,ts,payload",
    [(0, 0, b""), (1, 2, b"abc"), (4294967295, 123456789, os.urandom(30000))],
)
def test_roundtrip(seq, ts, payload):
    p = decode(encode(Packet(payload=payload, sequence_number=seq, timestamp=ts)))
    assert (p.payload, p.sequence_number, p.timestamp) == (payload, seq, ts)


def test_matches_protobuf_runtime():
    from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

    fd = descriptor_pb2.FileDescriptorProto(name="packet.proto", syntax="proto3")
    m = fd.message_type.add(name="Packet")
    for name, num, typ in [
        ("sequenceNumber", 1, 13),
        ("timestamp", 2, 13),
        ("payload", 5, 12),
    ]:
        m.field.add(name=name, number=num, type=typ, label=1)
    pool = descriptor_pool.DescriptorPool()
    pool.Add(fd)
    ref_cls = message_factory.GetMessageClass(pool.FindMessageTypeByName("Packet"))

    ref = ref_cls(
        sequenceNumber=7, timestamp=960, payload=b"\x01\x02"
    ).SerializeToString()
    assert decode(ref) == Packet(payload=b"\x01\x02", sequence_number=7, timestamp=960)
    parsed = ref_cls()
    parsed.ParseFromString(encode(Packet(payload=b"xyz", sequence_number=3)))
    assert (parsed.payload, parsed.sequenceNumber) == (b"xyz", 3)
