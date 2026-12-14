#!/var/jb/usr/bin/sh
# Runs on the phone as root (tools/jb/install.sh sends and starts it) once the bootstrap tar is
# unpacked over /var/jb: the bootstrap's own first-run steps, OpenSSH and Sileo with dpkg, logins
# by key only, and Sileo's icon.
set -e
J=/var/jb
D=$J/var/root/sailfish-setup
export PATH=$J/usr/local/sbin:$J/usr/local/bin:$J/usr/sbin:$J/usr/bin:$J/sbin:$J/bin:/usr/sbin:/usr/bin:/sbin:/bin
export TMPDIR=$J/tmp
cd /

if [ -f $J/prep_bootstrap.sh ]; then
	# dpkg's entries for iOS itself ("firmware"), the user database, the shells; without the
	# password dialog (logins are by key: set one later with "passwd mobile" for sudo)
	NO_PASSWORD_PROMPT=1 $J/prep_bootstrap.sh
fi

# These three read and write the kernel of a jailbroken phone through a plug-in the jailbreak
# brings (libkrw0-plugin). Nothing provides it here, and apt installs nothing while one
# dependency in dpkg's database is unmet.
for p in shshd libdimentio0 libkrw0; do
	if dpkg -s $p >/dev/null 2>&1; then
		dpkg --purge $p
	fi
done

# the first stage left its own sshd_config where the package's goes: the package's wins
dpkg --force-confnew -i $D/debs/*.deb

# sshd takes the first value it reads for an option, so ours go to the top of the package's file
C=$J/etc/ssh/sshd_config
if ! grep -q '^# sailfish: keys only' $C; then
	{
		echo '# sailfish: keys only (tools/jb/setup.sh)'
		echo 'PermitRootLogin prohibit-password'
		echo 'PasswordAuthentication no'
		echo 'KbdInteractiveAuthentication no'
		echo
		cat $C
	} > $C.new
	mv $C.new $C
fi
for u in root mobile; do
	mkdir -p $J/var/$u/.ssh
	cp $D/authorized_keys $J/var/$u/.ssh/authorized_keys
	chmod 700 $J/var/$u/.ssh
	chmod 600 $J/var/$u/.ssh/authorized_keys
done
chown -R 501:501 $J/var/mobile/.ssh

cp $D/rc.sailfish $J/etc/rc.sailfish
chmod 755 $J/etc/rc.sailfish

# Sileo takes its tool paths from the jailbreak it finds (marker files), and with none it runs
# /bin/rm, /bin/mkdir ..., which iOS does not have: its lists never get written and every source
# stays "Untitled Repo". This phone is what palera1n's rootless mode leaves on an iPhone 8 (arm64,
# iOS 16, Procursus under /var/jb), and Sileo knows that one by the file /cores/jbloader. An empty
# file is all it looks for.
mkdir -p /cores
[ -e /cores/jbloader ] || : > /cores/jbloader
chmod 644 /cores/jbloader

# the icon: LaunchServices learns of the application from uicache, as on a jailbroken phone
uicache -p $J/Applications/Sileo.app || echo "setup.sh: uicache failed ($?)"

rm -rf $D
echo "setup.sh: done; $(dpkg -l | grep -c '^ii') packages in dpkg's database"
