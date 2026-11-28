import os
import grp
from pathlib import Path
import socket
import subprocess

ENTRYPOINT = Path(__file__).resolve().parents[2] / 'entrypoint.sh'

def run_entrypoint(tmp_path, with_socket):
    commands=tmp_path/'bin';commands.mkdir()
    log=tmp_path/'commands.log'
    for name,body in {
        'id':'echo 0',
        'getent':'exit 1',
        'groupadd':'echo "groupadd $*" >> "$TEST_LOG"',
        'usermod':'echo "usermod $*" >> "$TEST_LOG"',
        'gosu':'echo "gosu $*" >> "$TEST_LOG"',
        'chown':'exit 0',
    }.items():
        p=commands/name;p.write_text('#!/bin/sh\n'+body+'\n');p.chmod(0o755)
    sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    path=tmp_path/'control.sock'
    try:
        if with_socket:sock.bind(str(path))
        env=dict(os.environ, PATH=str(commands)+':/usr/bin:/bin', PROJECT_ROOT=str(tmp_path/'project'), BTG_SOCKET=str(path), TEST_LOG=str(log))
        subprocess.run(['/bin/sh',str(ENTRYPOINT),'true'],env=env,check=True,capture_output=True,text=True)
        return log.read_text()
    finally:sock.close()

def test_socket_group_is_mapped_before_privilege_drop(tmp_path):
    log=run_entrypoint(tmp_path,True)
    mapping = 'usermod -aG ' + grp.getgrgid(os.getgid()).gr_name + ' appuser'
    assert mapping in log
    assert log.index(mapping) < log.index('gosu appuser true')

def test_absent_optional_socket_does_not_add_group(tmp_path):
    log=run_entrypoint(tmp_path,False)
    assert 'bluetoothgateway' not in log
    assert 'gosu appuser true' in log
