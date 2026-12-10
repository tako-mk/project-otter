def grading_status(feedback):
    if feedback is None:
        return "ungraded"
    draft = (feedback.draft_comment, feedback.draft_score, feedback.draft_max_points)
    published = (feedback.published_comment, feedback.published_score, feedback.published_max_points)
    if feedback.returned_at is not None and (draft == published or not (feedback.draft_comment or feedback.draft_score is not None)):
        return "returned"
    return "graded" if feedback.draft_comment or feedback.draft_score is not None else "ungraded"
