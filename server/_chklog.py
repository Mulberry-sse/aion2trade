import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect('8.134.99.145', username='root', password='Sangsien1112.', timeout=20)
cmds = [
    "grep -h 'data/craft' /var/log/nginx/access.log | tail -25",
    "grep -h 'data/inherit' /var/log/nginx/access.log | tail -12",
    "journalctl -u th-dashboard --no-pager -n 15 | tail -15",
]
for cmd in cmds:
    i, o, e = c.exec_command(cmd)
    print('==', cmd)
    print(o.read().decode('utf-8', 'replace'))
c.close()