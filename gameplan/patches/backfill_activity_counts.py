from gameplan.activity_counts import recount_activity_counts
from gameplan.gameplan.doctype.gp_reaction.gp_reaction import on_doctype_update as add_reaction_indexes


def execute():
	add_reaction_indexes()
	recount_activity_counts()
