from gameplan.patches.drop_search_index_for_sort_columns import execute as drop_search_index


def execute():
	# The index gained a content_hash column. Drop the old index and any half-built
	# temporary one, so the after-migrate rebuild starts from the new schema.
	drop_search_index()
