"""Keep the three most recently published GitHub releases and all Git tags."""
import argparse
import json
import subprocess


def expired_releases(pages):
    # GitHub uses UTC publication timestamps. IDs break ties within one second.
    published = {
        release['id']: release
        for page in pages for release in page
        if not release['draft'] and release['published_at']
    }
    return sorted(published.values(),
                  key=lambda r: (r['published_at'], r['id']), reverse=True)[3:]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='Delete releases instead of previewing')
    args = parser.parse_args()
    endpoint = 'repos/{owner}/{repo}/releases'
    result = subprocess.check_output(
        ['gh', 'api', '--paginate', '--slurp', endpoint + '?per_page=100'])
    old = expired_releases(json.loads(result))
    print(f'Older published releases: {len(old)}')
    for release in old:
        print('Deleting' if args.apply else 'Would delete', release['tag_name'])
        if args.apply:
            subprocess.run(['gh', 'api', '--method', 'DELETE',
                            f"{endpoint}/{release['id']}"], check=True)


if __name__ == '__main__':
    main()
