#!/bin/bash
set -e
cd ~ || exit

echo "Setting Up Bench..."

pip install frappe-bench
bench -v init frappe-bench --skip-assets --python "$(which python)" \
  --frappe-branch "${FRAPPE_BRANCH:-develop}"
cd ./frappe-bench || exit

bench -v setup requirements

echo "Setting Up Gameplan App..."
bench get-app gameplan "${GITHUB_WORKSPACE}"

echo "Setting Up Sites & Database..."

mkdir ~/frappe-bench/sites/gameplan.test
cp "${GITHUB_WORKSPACE}/.github/helper/site_config.json" ~/frappe-bench/sites/gameplan.test/site_config.json
# Serve the test site on localhost so browser tests can use secure-context APIs.
bench use gameplan.test

# The UI tests read public spaces without signing in (frontend/cypress/e2e/public), which
# needs public access switched on. Only for them: the server tests keep the shipped default
# (off). Set here, before `bench start`, because frappe caches site config per worker for
# up to a minute.
if [ -n "${GAMEPLAN_PUBLIC_ACCESS:-}" ]; then
  bench --site gameplan.test set-config --parse gameplan_public_access_enabled 1
fi

# The MariaDB client on current Ubuntu requires TLS by default, and the mariadb:10.6
# service container does not offer it (ERROR 2026). server-tests.yml does the same.
printf '[client]\nskip-ssl\n' > ~/.my.cnf

mariadb --host 127.0.0.1 --port 3306 -u root -p123 -e "SET GLOBAL character_set_server = 'utf8mb4'";
mariadb --host 127.0.0.1 --port 3306 -u root -p123 -e "SET GLOBAL collation_server = 'utf8mb4_unicode_ci'";

mariadb --host 127.0.0.1 --port 3306 -u root -p123 -e "CREATE DATABASE test_gameplan";
mariadb --host 127.0.0.1 --port 3306 -u root -p123 -e "CREATE USER 'test_gameplan'@'localhost' IDENTIFIED BY 'test_gameplan'";
mariadb --host 127.0.0.1 --port 3306 -u root -p123 -e "GRANT ALL PRIVILEGES ON \`test_gameplan\`.* TO 'test_gameplan'@'localhost'";

mariadb --host 127.0.0.1 --port 3306 -u root -p123 -e "FLUSH PRIVILEGES";


echo "Setting Up Procfile..."

sed -i 's/^watch:/# watch:/g' Procfile
sed -i 's/^schedule:/# schedule:/g' Procfile

echo "Setting up redisearch module..."
echo "loadmodule ${GITHUB_WORKSPACE}/.github/helper/redisearch.so" >> ./config/redis_cache.conf
chmod +x "${GITHUB_WORKSPACE}/.github/helper/redisearch.so"
cat ./config/redis_cache.conf

echo "Starting Bench..."

bench start &> bench_start.log &

CI=Yes bench build &
build_pid=$!

bench --site gameplan.test reinstall --yes
bench --site gameplan.test install-app gameplan
# The v16 migration job copies this helper from the PR candidate and then runs it against
# the *baseline* checkout, which predates the rename of the module-level index builder. Try
# the current name first and fall back, so the baseline install still gets an index.
bench --site gameplan.test execute gameplan.search_sqlite.rebuild_index \
  || bench --site gameplan.test execute gameplan.search_sqlite.build_index

# Wait for the asset build before starting browser tests.
wait $build_pid
